"ZH: ArrayReader 主工作台窗口。\n\n所有板配置文件的一个通用窗口。  这里没有硬件写入：真实\n会话仅发送协议读取命令；从未提供固件安装\n对于没有经过验证的更新功能的主板。\n\nEN: ArrayReader main workbench window.\n\nOne generic window for all board profiles.  No hardware writes here: real\nsessions send protocol read commands only; firmware install is never offered\nfor a board without verified update capability."
from __future__ import annotations
from ..i18n import tr as _tr
from .. import i18n as _i18n

import copy
import hashlib
import html
import inspect
import json
import math
import os
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from PySide6.QtCore import (Qt, QTimer, QSettings, QPointF, QRectF, QSize, QUrl,
                            QStandardPaths, QEvent, QLocale)
from PySide6.QtGui import (QAction, QColor, QFont, QKeySequence, QShortcut, QPainter,
                           QPixmap, QImage, QGuiApplication, QDesktopServices, QIcon, QBrush, QCursor)
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QLabel, QFrame, QSplitter, QTreeWidget, QTreeWidgetItem,
    QPlainTextEdit, QTextEdit, QComboBox, QCheckBox, QSlider, QStackedWidget, QScrollArea, QListWidget,
    QListWidgetItem, QFileDialog, QDialog, QLineEdit, QInputDialog, QTableWidget, QTableWidgetItem,
    QTextBrowser, QDoubleSpinBox, QSpinBox, QToolButton, QMenu, QHeaderView,
    QAbstractItemView, QFormLayout, QSizePolicy, QAbstractSpinBox, QProgressBar, QMessageBox, QMenuBar,
    QProxyStyle, QStyle)

from .. import protocol as P
from .. import r16
from .. import resources
from .. import demo as demo_module
from .. import firmware as F
from .. import calibration as calib
from ..semver import parse_semver
from .. import recorder as recmod
from .. import simulator as simmod
from .. import board_catalog as BC
from .. import update_policy as UP
from .. import recording_store as RS
from .. import rate_config as RC
from ..engine import Engine, BoardRecord, TempState
from ..firmware_service import FirmwareService
from ..software_update import SoftwareUpdateService, download_verified_asset, _os_norm, _arch_norm, _range_tuple, _utc
from ..components import (ComponentManager, ComponentError, fetch_component_catalog, ComponentCatalogCache,
                          component_catalog_effective_items, package_matches_catalog_item, validate_component_archive_bytes,
                          component_catalog_item_state, _range_contains, catalog_digest, _geometry_pair,
                          firmware_version_bounds)
from .theme import (load_all as load_themes, theme_names, resolve, icon,
                    stylesheet as theme_qss)
from .widgets import HeatmapWidget, LinePlot, ElidedLabel
from .workspace import (WorkspaceModel, WorkspaceTabs, RailButton, VIEW_ORDER, VIEW_PAGE, view_icon,
                        RAIL_BUTTON_WIDTH, RAIL_BUTTON_HEIGHT, RAIL_ICON_SIZE, RAIL_BUTTON_GAP,
                        RAIL_PITCH, RAIL_CARD_WIDTH, RAIL_CARD_MARGIN_X, RAIL_CARD_MARGIN_Y)
from ..version import APP_NAME, APP_VERSION, PROTOCOL_VERSION, ORGANIZATION
from ..brand_contract import BRAND_SYMBOL, wordmark_for_background
from .branding import BrandImageCache
from .update_dialogs import UpdateReadyDialog, format_bytes, format_rate
from .theme_picker import ThemePicker
from .theme_transition import ThemeRevealTransition
from .board_center import BoardCenterPage
from .sensor_library_host import attach_sensor_library
from .recording_save import SaveRecordingPanel, HistoryImportDialog, ExitDraftsDialog, SaveAsRecordDialog
from .rate_editor import RateEditor, attach_rate_preferences, load_rate_preferences, save_rate_preferences
from .csv_export_ui import CsvExportDialog, csv_export_available, open_csv_export_dialog, any_csv_export_running, cancel_all_csv_exports
from .. import csv_export as CX
from .. import array_geometry as AG
from .. import wiring_map as WM
from . import font_scale as FS
from . import dropdowns as DD
from .tooltip import install_tooltip_controller
from . import workbench_actions as WB
from .timeline import TimelineWidget
from ..theme_contract import BUILTIN_THEME_COUNT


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


class _OverflowMenuBarStyle(QProxyStyle):
    "ZH: 仅在原生菜单栏中把溢出按钮的扩展范围从 12 px 提到与顶栏控件一致的 28 px，使窄屏省略号可见可点；其余绘制沿用 Fusion。 EN: For the native menu bar only, raise the overflow button extent from 12 px to 28 px to match top-bar controls so the narrow-screen ellipsis is visible and clickable; all other drawing stays Fusion."

    def __init__(self, parent=None):
        super().__init__("Fusion")
        # ZH: 让样式对象归菜单栏所有，避免 Python/Qt 退出析构顺序导致离屏进程 0xC0000005；由父对象释放而不重复删除。
        # EN: Parent the style to the menu bar so Python/Qt destruction order cannot crash offscreen shutdown with 0xC0000005; the parent frees it once.
        if parent is not None:
            self.setParent(parent)

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PixelMetric.PM_ToolBarExtensionExtent:
            return 28
        return super().pixelMetric(metric, option, widget)


PAGE_WELCOME, PAGE_HEAT, PAGE_TREND, PAGE_CAL, PAGE_REC, PAGE_HEALTH, PAGE_DIAG, PAGE_FW, PAGE_HELP, PAGE_EXTENSIONS = range(10)
PAGE_BOARDS = 10
PAGE_NAMES = [_tr("msg.79cc871ca992"), _tr("msg.bc43f84d3913"), _tr("msg.376df657e6c7"), _tr("msg.a2ae3ee8e5d2"), _tr("msg.9058a1c2c59e"), _tr("msg.28ff5ffe95bb"), _tr("msg.e0b478941707"), _tr("msg.77cbfc012be0"), _tr("msg.adf465ebf0e6"), _tr("ui.extensions.title"), _tr("ui.board.title")]
PAGE_TITLES = [_tr("msg.79cc871ca992"), _tr("msg.66606228cf51"), _tr("msg.d261a2c42b5c"), _tr("msg.992ad26bdbfa"), _tr("msg.014a69a35799"), _tr("msg.de62d2da5d06"),
               _tr("msg.e0b478941707"), _tr("msg.7cd8dfb23fa9"), _tr("msg.adf465ebf0e6"), _tr("ui.extensions.title"), _tr("ui.board.title")]
# ZH: 页签显示名使用较短名称（记录/标定/诊断/固件），与页面完整标题分离且仍用稳定消息 ID。
# EN: Tab labels use shorter names (Records/Calibration/Diagnostics/Firmware) separate from full page titles while still keyed by stable message IDs.
WORKSPACE_TITLES = [PAGE_TITLES[0], PAGE_TITLES[1], PAGE_TITLES[2], PAGE_NAMES[3], PAGE_NAMES[4],
                    PAGE_TITLES[5], PAGE_NAMES[6], PAGE_NAMES[7], PAGE_NAMES[8], PAGE_NAMES[9], PAGE_NAMES[10]]

STATE_CN = {
    "idle": _tr("msg.c51d50bc7305"), "starting": _tr("msg.7e0798ca5201"), "waiting_first": _tr("msg.296088b7cb72"),
    "capturing": _tr("msg.b5de8dcb9458"), "stopping": _tr("msg.5ca83fba6dc0"), "stop_unconfirmed": _tr("msg.42ef8b15a878"),
    "lost": _tr("msg.dba858337545"), "disconnected": _tr("msg.3ed4150b7e9e"),
}
TEMP_STATUS_CN = {0: _tr("msg.ad385d382a9a"), 1: _tr("msg.fb0309dda465"), 2: _tr("msg.38093d864b7e"), 3: _tr("msg.92ef5e7e19e1"), 4: _tr("msg.3f576cf3135a"),
                  5: _tr("msg.f62884129e00"), 6: _tr("msg.1354374f768e"), -1: _tr("msg.1895545a3c86")}
TEMP_KIND_NAME = {1: _tr("msg.c8b5d759d78d"), 2: _tr("msg.8f4d904f89f6"), 3: _tr("msg.e9863004f345"), 4: _tr("msg.31bfce0c0b64"), 5: _tr("msg.a2f2c9ecfff2")}
# ZH: 热图控件低于该逻辑高度时，把坏点数量放入独立页脚标签，并把次要矩阵说明移入详情与提示。
# EN: Below this logical heat-widget height the bad-pixel count moves to a dedicated footer label and the secondary matrix note moves into details and tooltips.
HEAT_FOOTER_COMPACT_BELOW = 180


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
                 software_service: SoftwareUpdateService | None = None, components_manager: ComponentManager | None = None,
                 auto_update_check: bool = True, poll_update_close: bool = True, recording_store=None):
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
        old_global_lang = _i18n.current_language()
        _i18n.set_language(chosen_lang)
        if old_global_lang != chosen_lang:
            # ZH: 多窗口/测试进程切换过语言后，新窗口按选定语言刷新模块级显示词表，避免沿用上一种语言。
            # EN: After another window/test process switched language, refresh module display tables for the newly chosen language instead of keeping the previous language.
            _i18n.retranslate_module_globals(old_global_lang)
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
        elif len(self.themes) < BUILTIN_THEME_COUNT or getattr(resources, "THEME_MISSING", ()):
            self._theme_resource_problem = ("partial", len(self.themes))
            self._theme_resource_warning = _tr("ui.theme.fallback_partial", _0=len(self.themes))
        elif self._theme_resource_errors:
            self._theme_resource_problem = ("errors", len(self._theme_resource_errors))
            self._theme_resource_warning = _tr("ui.theme.fallback_errors", _0=", ".join(self._theme_resource_errors))
        self.theme_id = str(self.settings.value("theme", "system") or "system")
        if self.theme_id not in self.themes and self.theme_id != "system":
            self.theme_id = "system"
        self.font_scale = FS.read_percent(self.settings)
        try:
            QApplication.instance().setProperty("arFontScalePercent", self.font_scale)
        except Exception:
            pass
        self.colors = {}
        self.engine = engine or Engine()
        # ZH: 09：恢复按稳定板卡/接口/模式/方向区分的帧率偏好；只记录成功 START 的请求值，不把 ACK 量化值当偏好。 EN: 09: restore per stable board/interface/mode/direction rate preferences; only successful START requests are recorded (never the quantised ACK).
        try:
            self.rate_prefs = attach_rate_preferences(self.engine, self.settings)
        except Exception:
            self.rate_prefs = RC.RatePreferences()
        try:
            self.engine.recording_guard = self._rate_change_guard
        except Exception:
            pass
        self._rate_editor_sig = None
        cache_root = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
                          or (Path.home() / ".arrayreader"))
        self.fw = firmware_service or FirmwareService(cache_root / "firmware")
        self._cache_root = cache_root
        # ZH: 任务05：更新偏好唯一权威策略必须在构造更新服务/任何启动联网之前完成迁移与安装器交接消费。 EN: Task 05: the single update-policy authority must migrate preferences and consume any installer handoff before the service is constructed or any startup network activity.
        self.update_policy = None
        self._update_boot = None
        self._update_policy_error = ""
        self._update_policy_notice = ""
        try:
            self.update_policy = UP.UpdatePolicy(UP.QtSettingsBackend(self.settings), runtime=UP.current_runtime_context())
            self._update_boot = self.update_policy.bootstrap()
            if getattr(self._update_boot, "needs_confirmation", False):
                self._update_policy_notice = _tr("ui.update.policy.bootstrap_needs_confirm")
        except Exception as exc:
            self._update_policy_error = type(exc).__name__ + ": " + str(exc)
            self._update_policy_notice = _tr("ui.update.policy.bootstrap_failed")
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
        self._auto_update_check_enabled = bool(auto_update_check)
        self._software_dialog = None
        self._software_chip_sig = None
        # ZH: 更新安装确认/受控退出状态：记录已提示的资产身份，避免同一会话反复弹框；交接进行中锁定新操作。
        # EN: Update-install prompt/controlled-exit state: remember prompted asset identities to avoid repeat prompts in one session; lock new actions while handing off.
        self._update_prompted_identities = set()
        self._install_exit_in_progress = False
        self._install_exit_active = False
        self._install_exit_plan = None
        # ZH: 供状态栏/详情只读的交接阶段：idle / pending / handoff / blocked；notice 为当前语言的简短说明。 EN: Read-only handoff stage for the status bar/details: idle / pending / handoff / blocked; notice holds a short localised explanation.
        self._update_handoff_state = "idle"
        self._update_handoff_notice_text = ""
        # ZH: 最近一次启动器结果与其统一分类；只用于进度绑定/错误记录，绝不作为额外退出许可。 EN: Last launcher result and its unified classification; used for progress binding/diagnostics only, never as extra exit permission.
        self._last_handoff_info = None
        self._last_handoff_outcome = ""
        self._last_handoff_outcome_message = ""
        self._last_handoff_plan = None
        self._pending_handoff = None
        self._handoff_confirm_timer = None
        self._last_handoff_check = None
        self._update_close_request_thread = None
        self._update_close_timer = None
        self._update_close_nonce = None
        self._update_close_prompting = False
        self._accepted_close_request = None
        self._update_close_last_identity = None
        self._update_close_invalidated = None
        self._update_close_active_dialog = None
        self._update_close_received_at = None
        self._update_close_deadline = None
        self._update_close_confirm_deadline = None
        self._update_close_timed_out = False
        self._update_close_confirm_timeout = 35.0
        self._update_close_total_timeout = 43.0
        self._update_close_request_max_age = 8.0
        self._pending_update_exit = None
        self._install_confirm_prompting = False
        self._update_lock_enabled = {}
        self._timeline_override = None
        self._view_pause_codes = None
        self._view_pause_meta = None
        self._media_saved_board = None
        self._media_saved_view = None
        self._update_close_app_dir = None
        self._update_close_target_dir = None
        self._poll_update_close_enabled = bool(poll_update_close)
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
        # ZH: 侧栏手动覆盖、上次展开宽度与窄窗抽屉状态；仅影响界面。 EN: Manual sidebar override, last expanded width and narrow drawer state; UI only.
        self._side_last_width = 260
        self._side_drawer_active = False
        self._side_visible_last = False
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
        self._mru_cycle = None
        self._mru_cycling = False
        self._mru_filter_installed = False
        self._board_view_state = {}
        self._boards_pending = None
        self._boards_choice_key = None
        self._boards_origin_page = None
        # ZH: 任务07：所有录制先写私有草稿；仅显式保存面板才发布正式记录并进入最近索引。 EN: Task 07: recordings write private drafts first; only the explicit save panel publishes a formal record and adds it to Recent.
        try:
            self.recording_store = recording_store if recording_store is not None else RS.RecordingStore()
        except Exception:
            self.recording_store = None
        self._active_recording_drafts = {}
        self._save_panels = {}
        self._csv_export_dialogs = []
        self._last_recording_save = None
        self._recording_pending_poll = False
        self._unread_count = 0
        self._help_entries = []
        self._help_loaded = False
        self._help_current_id = None
        self._force_tree = True
        self._last_fw_ctx_sig = None
        self._replay_speed = 1.0
        self._pending_arrow = False
        self._brand_cache = BrandImageCache()
        # ZH: 10/10B/12/13：接线预设库、对话框引用、档案面板与教程入口（均不启动采集、不写记录）。
        # EN: 10/10B/12/13: wiring preset store, dialog refs, profile panel and tutorial hooks (none start capture or write records).
        self.wiring_preset_store = None
        self._wiring_dialog = None
        self._gesture_dialog = None
        self._board_raw_dialog = None
        self._wiring_status_sig = None
        self._tutorial_hooks = None
        try:
            from .sensor_library_host import attach_profile_components
            attach_profile_components(self, wiring_presets_provider=self._wiring_preset_list,
                                      wiring_editor_callback=self._open_wiring_from_profile)
            self.sensor_profile_panel.setObjectName("sensorProfilePanel")
            try:
                self.sensor_profile_panel.message.connect(self._on_profile_message)
                self.sensor_profile_panel.applied.connect(lambda *_: self._after_profile_applied())
            except Exception:
                pass
        except Exception as exc:
            try:
                import sys as _sys
                print("profile attach failed:", exc, file=_sys.stderr)
            except Exception:
                pass
        try:
            self.csv_export_mapping = self._csv_export_mapping_for
            self.csv_export_sensor_context = self._csv_sensor_context_for_export
            self.engine.sensor_context_provider = self._sensor_context_for_recording
        except Exception:
            pass
        _i18n.begin_binding_capture()
        self._build_ui()
        if self._theme_resource_warning:
            self._log("WARN", _tr("msg.e848ddd48253"), self._theme_resource_warning)
        self._restore_settings()
        self._bind_shortcuts()
        try:
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self)
                self._mru_filter_installed = True
        except Exception:
            self._mru_filter_installed = False
        install_tooltip_controller(self)
        self._apply_theme(self.theme_id, persist=False)
        self.theme_transition = ThemeRevealTransition(self)
        self._load_help_index()
        self._refresh_fw_view()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(33)
        # 05 第三档：download_ask 后台自动下载协调器与非打断底栏（只在启动检查后、授权且空闲时下载；绝不自动安装/退出）。
        # 05 stage 3: background auto-download coordinator + non-interrupting strip (only after startup check, authorized and idle; never auto-installs/exits).
        self.update_background = None
        try:
            from .update_background import BackgroundUpdateCoordinator
            self.update_background = BackgroundUpdateCoordinator(self, cache_root=cache_root)
            self._mount_update_task_item()
        except Exception as exc:
            self.update_background = None
            try:
                self._log("WARN", _tr("ui.update.title"), "background update: " + type(exc).__name__ + ": " + str(exc))
            except Exception:
                pass
        self.engine.start()
        self._set_page(PAGE_WELCOME if not self.engine.boards else PAGE_HEAT)
        self.refresh()
        self._text_bindings = _i18n.end_binding_capture()
        self._bind_page_title(PAGE_TITLES[self.page])
        # ZH: 11：教程入口由 app.py 在主窗口 show() 后安装（可注入定位器）；直接构造 MainWindow 的测试/嵌入方可自行 install_entry_hooks。
        # EN: 11: tutorial entries are installed by app.py after show() (locator injectable); tests/embedders constructing MainWindow directly may call install_entry_hooks themselves.
        if self._auto_update_check_enabled:
            QTimer.singleShot(0, self._software_auto_check)
        QTimer.singleShot(0, self._recover_crashed_drafts_startup)
        if self._poll_update_close_enabled:
            self._update_close_timer = QTimer(self)
            self._update_close_timer.timeout.connect(self._poll_update_close_request)
            self._update_close_timer.start(500)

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
        # ZH: VS Code 式菜单栏：小品牌图标 + 可展开文字菜单 + 命令搜索；右侧只保留窗口布局和真实采集运行保护。
        # EN: VS Code style menu bar: compact brand icon + text menus + command search; the right side keeps only window layout and real-capture protection.
        self.top = QFrame()
        self.top.setObjectName("top")
        top = QHBoxLayout(self.top)
        top.setContentsMargins(6, 4, 8, 4)
        top.setSpacing(4)
        self.logo_btn = QPushButton()
        self.logo_btn.setObjectName("logoButton")
        self.logo_btn.setFlat(True)
        self.logo_btn.setToolTip(_tr("msg.7b4e49131017"))
        self.logo_btn.setAccessibleName(_tr("msg.7b4e49131017"))
        self.logo_btn.setProperty("brand_symbol", "top")
        self.logo_btn.setProperty("icon_name", "logo")
        self.logo_btn.setIcon(icon("logo", self.colors.get("text", "#222222")))
        self.logo_btn.setIconSize(QSize(22, 22))
        self.logo_btn.setFixedSize(30, 30)
        self.logo_btn.clicked.connect(lambda: self._set_page(PAGE_WELCOME))
        top.addWidget(self.logo_btn)
        self.menu_bar = QMenuBar(self.top)
        self.menu_bar.setNativeMenuBar(False)
        self.menu_bar.setObjectName("workbenchMenuBar")
        # ZH: 原生 QMenuBar 溢出按钮默认仅 12 px；以 Fusion 代理样式扩大其命中区域，使 520 宽时可见可点。
        # EN: The native QMenuBar overflow button defaults to 12 px; a Fusion proxy style enlarges its hit area so it is visible and clickable at 520 width.
        self._menu_overflow_style = _OverflowMenuBarStyle(self.menu_bar)
        self.menu_bar.setStyle(self._menu_overflow_style)
        self.menu_bar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.menu_bar.setMinimumWidth(0)
        self.menus = {}
        self.menu_bar_actions = {}
        for _menu_spec in WB.TOP_MENUS:
            _menu = WB.build_menu(self, _menu_spec.id)
            self.menus[_menu_spec.id] = _menu
            self.menu_bar_actions[_menu_spec.id] = self.menu_bar.addMenu(_menu)
        top.addWidget(self.menu_bar, 0)
        top.addStretch(1)
        self.search_btn = self._btn(top, _tr("msg.f339b6438fd1"), "search",
                                    _tr("msg.c566fd18de95"), lambda: self._open_palette(), "paletteButton")
        self.search_btn.setMinimumWidth(44)
        self.search_btn.setMaximumWidth(420)
        self.search_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        top.setStretchFactor(self.search_btn, 1)
        top.addStretch(1)
        self.badge = self._label(_tr("msg.211357d22f4d"), "badge")
        self.badge.setToolTip(_tr("msg.694ddcdc9a62"))
        top.addWidget(self.badge)
        self.cur_label = self._label("", "small")
        self.cur_label.setMaximumWidth(280)
        top.addWidget(self.cur_label)
        self.top_version = QPushButton("")
        self.top_version.setObjectName("link")
        self.top_version.setToolTip(_tr("msg.fc7efc13c657"))
        self.top_version.clicked.connect(self._open_current_fw_center)
        self.top_version.setVisible(False)
        self.top_version.setMaximumWidth(230)
        top.addWidget(self.top_version)
        self.side_toggle_btn = QToolButton()
        self.side_toggle_btn.setObjectName("linkIcon")
        self.side_toggle_btn.setProperty("icon_name", "panel")
        self.side_toggle_btn.setIcon(icon("panel", self.colors.get("text", "#222222")))
        self.side_toggle_btn.setIconSize(QSize(16, 16))
        self.side_toggle_btn.setFixedSize(28, 28)
        self.side_toggle_btn.clicked.connect(self._toggle_side)
        top.addWidget(self.side_toggle_btn)
        self.output_toggle_btn = QToolButton()
        self.output_toggle_btn.setObjectName("linkIcon")
        self.output_toggle_btn.setProperty("icon_name", "log")
        self.output_toggle_btn.setIcon(icon("log", self.colors.get("text", "#222222")))
        self.output_toggle_btn.setIconSize(QSize(16, 16))
        self.output_toggle_btn.setFixedSize(28, 28)
        self.output_toggle_btn.clicked.connect(self._toggle_log)
        top.addWidget(self.output_toggle_btn)
        self.main_btn = self._btn(top, _tr("msg.79cc871ca992"), "play", _tr("msg.3d1d2d6aefc5"), self._main_action, "mainAction")
        self.stop_all_btn = QToolButton()
        self.stop_all_btn.setObjectName("stopAll")
        self.stop_all_btn.setProperty("icon_name", "stop_all")
        self.stop_all_btn.setIcon(icon("stop_all", self.colors.get("text", "#222222")))
        self.stop_all_btn.setIconSize(QSize(16, 16))
        self.stop_all_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.stop_all_btn.setText(_tr("ui.capture.stop_all"))
        self.stop_all_btn.setToolTip(_tr("ui.capture.stop_all_tip"))
        self.stop_all_btn.setAccessibleName(_tr("ui.capture.stop_all"))
        self.stop_all_btn.clicked.connect(lambda: self._show_stop_all_menu(real_only=True))
        top.addWidget(self.stop_all_btn)
        # ZH: 旧顶栏控件保留属性（供更新锁定/兼容引用）但不再进入顶栏，也不存在主题/帮助迁移项。
        # EN: Legacy top-bar widgets keep attributes for update locking/compatibility but never enter the top bar; there is no theme/help migration entry.
        self.record_btn = self._btn(None, _tr("msg.9058a1c2c59e"), "record", _tr("msg.02b32285aa34"), self._toggle_record)
        self.theme_btn = self._btn(None, _tr("msg.e848ddd48253"), "palette", _tr("msg.9656266a95ee"), self._open_theme_picker)
        self.theme_btn.setVisible(False)
        self.help_btn = self._btn(None, "", "help", _tr("msg.d96a96b619b4"), self._context_help)
        self.help_btn.setAccessibleName(_tr("msg.bf939021425b"))
        self.help_btn.setVisible(False)
        self.record_btn.setVisible(False)
        self.top_more_btn = QToolButton()
        self.top_more_btn.setObjectName("topMore")
        self.top_more_btn.setProperty("icon_name", "more")
        self.top_more_btn.setIcon(icon("more", self.colors.get("text", "#222222")))
        self.top_more_btn.setIconSize(QSize(16, 16))
        self.top_more_btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.top_more_btn.setToolTip(_tr("ui.top.more_tip"))
        self.top_more_btn.setAccessibleName(_tr("ui.top.more_tip"))
        self.top_more_btn.clicked.connect(self._show_top_more_menu)
        self.top_more_btn.setVisible(False)
        top.addWidget(self.top_more_btn)
        self.top_hidden = set()
        self._top_fit_sig = None
        self._top_search_mode = "full"
        self._main_bg_variants = None
        self._main_bg_mode = "full"
        self._main_bg_state = None
        self._heat_compact = False
        self.main_btn.setVisible(False)
        self.stop_all_btn.setVisible(False)
        self.top_menu_overflow_seen = []
        outer.addWidget(self.top)

        # ---- body | ZH:  -  -  身体
        body = QHBoxLayout()
        body.setContentsMargins(4, 4, 4, 4)
        body.setSpacing(0)
        self.body_layout = body
        outer.addLayout(body, 1)

        # ZH: 活动栏使用同一组几何常量；页面数组保持原页顺序，视觉按使用频率重排。
        # EN: The rail uses one geometry source; the page array keeps page order while the visual order prioritises frequent entries.
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        self.rail.setFixedWidth(RAIL_CARD_WIDTH)
        self.rail.setProperty("merged", False)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(RAIL_CARD_MARGIN_X, RAIL_CARD_MARGIN_Y, RAIL_CARD_MARGIN_X, RAIL_CARD_MARGIN_Y)
        rl.setSpacing(RAIL_BUTTON_GAP)
        self.rail_buttons = []
        rail_icons = ["logo", "map", "wave", "calib", "records", "temp", "log", "shield", "help"]
        rail_tips = [_tr("msg.21ffed0040a2"), _tr("msg.66606228cf51"), _tr("msg.d261a2c42b5c"), _tr("msg.992ad26bdbfa"), _tr("msg.014a69a35799"),
                     _tr("msg.770bc7341ab1"), _tr("msg.e0b478941707"), _tr("msg.7cd8dfb23fa9"), _tr("msg.bf939021425b")]
        for i, (ic, tip) in enumerate(zip(rail_icons, rail_tips)):
            b = RailButton(ic)
            b.setProperty("icon_name", ic)
            b.setIcon(icon(ic, self.colors.get("text", "#222222")))
            b.setIconSize(QSize(RAIL_ICON_SIZE, RAIL_ICON_SIZE))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda checked=False, page=i: self._rail_activate_page(page))
            self.rail_buttons.append(b)
        self._rail_tip_keys = ["msg.21ffed0040a2", "msg.66606228cf51", "msg.d261a2c42b5c", "msg.992ad26bdbfa",
                               "msg.014a69a35799", "msg.770bc7341ab1", "msg.e0b478941707", "msg.7cd8dfb23fa9", "msg.bf939021425b"]
        self.rail_extensions = RailButton("extensions")
        self.rail_extensions.setIcon(icon("extensions", self.colors.get("text", "#222222")))
        self.rail_extensions.setIconSize(QSize(RAIL_ICON_SIZE, RAIL_ICON_SIZE))
        self.rail_extensions.setToolTip(_tr("ui.extensions.title"))
        self.rail_extensions.setAccessibleName(_tr("ui.extensions.title"))
        self.rail_extensions.clicked.connect(lambda checked=False: self._rail_activate_page(PAGE_EXTENSIONS))
        self.rail_layout = rl
        self.rail_more = RailButton("more")
        self.rail_more.setCheckable(False)
        self.rail_more.setIcon(icon("more", self.colors.get("text", "#222222")))
        self.rail_more.setToolTip(_tr("ui.rail.more"))
        self.rail_more.setAccessibleName(_tr("ui.rail.more"))
        self.rail_more.clicked.connect(self._show_rail_more)
        self.rail_settings = RailButton("settings")
        self.rail_settings.setCheckable(False)
        self.rail_settings.setIcon(icon("settings", self.colors.get("text", "#222222")))
        self.rail_settings.setToolTip(_tr("msg.07ea2267ad15"))
        self.rail_settings.clicked.connect(self._show_gear_menu)
        self._rail_page_buttons = list(self.rail_buttons) + [self.rail_extensions]
        self._rail_priority = [1, 2, 4, 5, 3, 0, 9, 6, 7, 8]
        for page in self._rail_priority:
            rl.addWidget(self._rail_page_buttons[page])
        rl.addWidget(self.rail_more)
        rl.addStretch(1)
        rl.addWidget(self.rail_settings)
        self.rail.setVisible(False)
        self.rail.installEventFilter(self)
        self._rail_hidden = []
        body.addWidget(self.rail)

        # ZH: 水平分隔器保留拖动能力；外层宿主在侧栏收起时提供 4px 间隙，展开时让活动栏与设备树共边。
        # EN: The horizontal splitter keeps drag support; its host exposes a 4px gap when the sidebar is hidden and lets rail/sidebar share an edge when expanded.
        self.hsplit = QSplitter(Qt.Horizontal)
        self.hsplit.setObjectName("hsplit")
        self.hsplit.setHandleWidth(4)
        self.hsplit.setChildrenCollapsible(False)
        self.split_host = QWidget()
        self.split_host.setObjectName("splitHost")
        split_lay = QHBoxLayout(self.split_host)
        split_lay.setContentsMargins(0, 0, 0, 0)
        split_lay.setSpacing(0)
        self.split_host_layout = split_lay
        split_lay.addWidget(self.hsplit)
        body.addWidget(self.split_host, 1)
        self._build_sidebar()

        right = QWidget()
        right.setObjectName("workspaceCard")
        self.workspace_card = right
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(0)
        self.hsplit.addWidget(right)
        self.hsplit.setStretchFactor(1, 1)

        # ZH: 旧页头标签保留对象与消息绑定以兼容测试/无障碍，但不再显示重复大标题；中央顶部改为编辑器页签栏。
        # EN: Legacy header labels keep their objects and message bindings for tests/accessibility, but the duplicate big title is hidden; the editor tab strip replaces it.
        self.page_title = self._label(PAGE_TITLES[0], "heading")
        self.page_title.setVisible(False)
        self.page_sub = self._label("", "small")
        self.page_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.page_sub.setVisible(False)
        self.help_inline = self._btn(None, _tr("msg.9be774c9f42e"), None, _tr("msg.335eb79e60ab"), self._context_help, "link")
        self.help_inline.setVisible(False)
        self._workspace_model = WorkspaceModel(VIEW_ORDER)
        self.workspace = WorkspaceTabs(self._workspace_model, right, title_for=self._workspace_title)
        self.workspace.setObjectName("workspaceTabs")
        self.workspace.viewRequested.connect(self._on_workspace_view_requested)
        self.workspace.stateChanged.connect(self._on_workspace_state_changed)
        self.side_restore_btn = QToolButton()
        self.side_restore_btn.setObjectName("sideRestore")
        self.side_restore_btn.setProperty("icon_name", "panel")
        self.side_restore_btn.setIcon(icon("panel", self.colors.get("text", "#222222")))
        self.side_restore_btn.setIconSize(QSize(16, 16))
        self.side_restore_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.side_restore_btn.setText(_tr("ui.sidebar.expand"))
        self.side_restore_btn.setToolTip(_tr("ui.sidebar.expand_tip"))
        self.side_restore_btn.setAccessibleName(_tr("ui.sidebar.expand"))
        self.side_restore_btn.clicked.connect(self._toggle_side)
        self.side_restore_btn.setVisible(False)
        self.workspace.layout().insertWidget(0, self.side_restore_btn)
        rlay.addWidget(self.workspace)
        # ZH: 上部分割面板自上而下容纳数据页与共享时间轴：数据页伸展，时间轴按内容取高；欢迎页无任务时时间轴自行隐藏。
        # EN: The upper splitter stacks the data page above the shared timeline: the page stretches while the timeline keeps its content height; the timeline hides itself on a static welcome page.
        self.upper_split = QSplitter(Qt.Vertical)
        self.upper_split.setObjectName("workspaceUpperSplit")
        self.upper_split.setHandleWidth(3)
        self.upper_split.setChildrenCollapsible(False)
        rlay.addWidget(self.upper_split, 1)
        self.timeline = TimelineWidget(self, right)

        # ZH: vsplit 仍承载上部分割面板、输出区与收起条，保留输出区拖动能力；顺序严格为数据页→时间轴→输出。
        # EN: vsplit still holds the upper splitter, output panel and collapsed bar, keeping output resizing; the order is strictly data page, timeline, output.
        self.vsplit = QSplitter(Qt.Vertical)
        self.vsplit.setObjectName("vsplit")
        self.vsplit.setHandleWidth(3)
        self.vsplit.setChildrenCollapsible(False)
        rlay.addWidget(self.vsplit, 1)

        self.stack = QStackedWidget()
        self.stack.setObjectName("workspaceStack")
        self.upper_split.addWidget(self.stack)
        self._build_pages()
        for _i in range(self.stack.count()):
            _page = self.stack.widget(_i)
            _page.setProperty("workspacePage", True)
            _page.setAttribute(Qt.WA_StyledBackground, True)
        self.upper_split.addWidget(self.timeline)
        self.upper_split.setStretchFactor(0, 1)
        self.upper_split.setStretchFactor(1, 0)
        self.upper_split.setSizes([480, max(36, self.timeline.sizeHint().height())])
        self.vsplit.addWidget(self.upper_split)
        self._build_log_panel()
        self.vsplit.setStretchFactor(0, 1)
        self.vsplit.setSizes([560, 120, 0])

        self._build_statusbar()
        outer.addWidget(self.statusbar)
        self._prepare_menu_overflow()

    # ------------------------------------------------------------------ sidebar | ZH: ------------------------------------------------------------------ 侧边栏
    def _build_sidebar(self):
        self.side = QWidget()
        self.side.setObjectName("sidePanel")
        self.side.setProperty("merged", False)
        self.side.setAttribute(Qt.WA_StyledBackground, True)
        self.side.setMinimumWidth(215)
        self.side.setMaximumWidth(360)
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(8, 4, 8, 6)
        sl.setSpacing(4)
        sl.addWidget(self._label(_tr("msg.01f2c16cda65"), "section"))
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
        self.btn_experience = QPushButton(_tr("ui.board.welcome"))
        self.btn_experience.setObjectName("primary")
        self.btn_experience.setToolTip(_tr("ui.board.welcome_tip"))
        self.btn_experience.clicked.connect(self._experience_offline)
        row.addWidget(self.btn_experience)
        # ZH: 侧栏入口只进入板卡中心；高级预设保留在仿真菜单、板卡中心高级菜单和欢迎页高级菜单，必须显式选择。 EN: The sidebar entry only opens Boards; advanced presets remain explicit in the Simulation menu, the Board center advanced menu and the welcome advanced menu.
        self.btn_add_sim = QPushButton(_tr("ui.board.sidebar_add"))
        self.btn_add_sim.setToolTip(_tr("ui.board.welcome_tip"))
        self.btn_add_sim.clicked.connect(lambda checked=False: self._open_board_center())
        row.addWidget(self.btn_add_sim)
        sl.addLayout(row)

        row2 = QHBoxLayout()
        self.btn_connect_serial = QPushButton(_tr("ui.sidebar.connect"))
        self.btn_connect_serial.setToolTip(_tr("msg.cbfa5db3c521"))
        self.btn_connect_serial.clicked.connect(self._open_device_dialog)
        row2.addWidget(self.btn_connect_serial)
        self.btn_open_record = QPushButton(_tr("ui.sidebar.open_record"))
        self.btn_open_record.clicked.connect(self._open_record_dialog)
        row2.addWidget(self.btn_open_record)
        sl.addLayout(row2)

        # ZH: 次要示例收进“示例…”菜单，连接与记录等常用操作保持常驻。
        # EN: Secondary samples live in the Examples menu while frequent Connect/Records actions stay visible.
        self.btn_demos = QToolButton()
        self.btn_demos.setObjectName("demoMenu")
        self.btn_demos.setText(_tr("ui.sidebar.examples"))
        self.btn_demos.setToolTip(_tr("ui.sidebar.examples_tip"))
        self.btn_demos.setAccessibleName(_tr("ui.sidebar.examples"))
        self.btn_demos.setPopupMode(QToolButton.InstantPopup)
        demo_menu = QMenu(self.btn_demos)
        for nm, fn in ((_tr("msg.5181316d90b6"), "dialogue.bin"), (_tr("msg.638b70041b8d"), "sim_2x3_both.bin"),
                       (_tr("msg.5b1268fc8c6f"), "sim_24x40_both.bin")):
            act = demo_menu.addAction(nm)
            act.setToolTip(_tr("msg.c46897c4eeef") + fn + _tr("msg.59cb97b40780"))
            act.triggered.connect(lambda checked=False, f=fn: self.open_demo_named(f))
        self.btn_demos.setMenu(demo_menu)
        sl.addWidget(self.btn_demos, 0, Qt.AlignLeft)
        self.side_info = self._label(_tr("msg.999955a9ec32"), "tiny")
        self.side_info.setWordWrap(True)
        sl.addWidget(self.side_info)
        self.capture_section_label = self._label(_tr("msg.c67aa9f06d5c"), "section")
        sl.addWidget(self.capture_section_label)
        form = QGridLayout()
        form.setHorizontalSpacing(4)
        form.addWidget(QLabel(_tr("msg.ed0eea8f20ba")), 0, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("P2", 2)
        self.mode_combo.addItem("B", 1)
        self.mode_combo.addItem("F", 3)
        form.addWidget(self.mode_combo, 0, 1)
        # ZH: 09：先选板再输入整帧率；控件含范围/帧周期/确认值/超限提示，内部下拉保留常用值+最近值+当前上限。
        # EN: 09: choose a board then type the whole-frame rate; the editor shows range/period/ACK/over-limit and its dropdown keeps common + recent + current-cap values.
        self.rate_editor = RateEditor(self.side, prefs=getattr(self.engine, "rate_preferences", None) or self.rate_prefs)
        self.rate_editor.setObjectName("rateEditor")
        self.rate_editor.confirmed.connect(self._on_rate_confirmed)
        self.rate_editor.rateChangeRequested.connect(self._on_rate_change_requested)
        form.addWidget(self.rate_editor, 1, 0, 1, 4)
        # 兼容旧代码/测试的属性别名：指向编辑器内部下拉/输入；新逻辑请使用 rate_editor。
        self.rate_combo = self.rate_editor.combo
        self.rate_edit = self.rate_editor.edit
        self.single_check = QCheckBox(_tr("msg.fe8c4f4db264"))
        form.addWidget(self.single_check, 2, 0, 1, 2)
        self.dir_combo = QComboBox()
        # ZH: 窄控件用简明方向缩写，完整说明（行发列收/反向）放在当前方向提示中。
        # EN: Narrow control uses concise direction abbreviations while the full explanation stays in the current-direction tooltip.
        self.dir_combo.addItem(_tr("ui.controls.dir.fwd_short"), 1)
        self.dir_combo.addItem(_tr("ui.controls.dir.rev_short"), 2)
        self.dir_combo.currentIndexChanged.connect(self._dir_changed)
        form.addWidget(self.dir_combo, 2, 2, 1, 2)
        sl.addLayout(form)
        self.rate_budget_btn = QPushButton(_tr("ui.rate.budget_link"))
        self.rate_budget_btn.setObjectName("link") if False else self.rate_budget_btn.setObjectName("paletteButton")
        self.rate_budget_btn.setAutoDefault(False)
        self.rate_budget_btn.setDefault(False)
        self.rate_budget_btn.setToolTip(_tr("ui.rate.budget_link"))
        self.rate_budget_btn.clicked.connect(lambda checked=False: self._open_rate_budget())
        sl.addWidget(self.rate_budget_btn, 0, Qt.AlignLeft)
        # ZH: 12：侧栏折叠传感器选择器 + 上电沿用提示 + 固定安装勾选；只反映/切换档案，绝不自动开始或调零。
        # EN: 12: sidebar collapsible sensor selector + power-on reuse prompt + fixed-install check; reflects/switches profiles only, never auto-starts or tares.
        self.side_sensor_label = self._label(_tr("ui.profile.title"), "section")
        sl.addWidget(self.side_sensor_label)
        if hasattr(self, "sensor_profile_panel"):
            sl.addWidget(self.sensor_profile_panel)
        # ZH: 10：接线映射与 10B 划线识别入口；打开编辑器/向导不会自动 START 或改动旧记录。
        # EN: 10: wiring mapping and 10B swipe recognition entries; opening the editor/wizard never auto-STARTs or rewrites old records.
        self.wiring_row = QHBoxLayout()
        self.wiring_btn = QPushButton(_tr("ui.wiring.menu"))
        self.wiring_btn.setObjectName("wiringOpenBtn")
        self.wiring_btn.setToolTip(_tr("ui.wiring.menu.tip"))
        self.wiring_btn.setAccessibleName(_tr("ui.wiring.menu"))
        self.wiring_btn.clicked.connect(lambda checked=False: self._open_wiring_editor())
        self.wiring_row.addWidget(self.wiring_btn)
        self.wiring_gesture_btn = QPushButton(_tr("ui.wiring.sidebar.gesture"))
        self.wiring_gesture_btn.setObjectName("gestureOpenBtn")
        self.wiring_gesture_btn.setToolTip(_tr("ui.gesture.menu.tip"))
        self.wiring_gesture_btn.setAccessibleName(_tr("ui.gesture.menu"))
        self.wiring_gesture_btn.clicked.connect(lambda checked=False: self._open_gesture_wizard())
        self.wiring_row.addWidget(self.wiring_gesture_btn)
        sl.addLayout(self.wiring_row)
        self.wiring_status = self._label(_tr("ui.wiring.sidebar.none"), "tiny")
        self.wiring_status.setObjectName("wiringStatus")
        self.wiring_status.setWordWrap(True)
        sl.addWidget(self.wiring_status)
        self.sim_hint = self._label("", "tiny")
        self.sim_hint.setWordWrap(True)
        sl.addWidget(self.sim_hint)
        # ZH: 窄窗抽屉的可见关闭入口（仅抽屉模式显示）；不打开新页。 EN: Visible close entry for the narrow drawer (shown only in drawer mode); never opens a new page.
        self.side_drawer_close = QToolButton(self.side)
        self.side_drawer_close.setObjectName("sideDrawerClose")
        self.side_drawer_close.setText("×")
        self.side_drawer_close.setToolTip(_tr("ui.sidebar.close_drawer"))
        self.side_drawer_close.setAccessibleName(_tr("ui.sidebar.close_drawer"))
        self.side_drawer_close.setAutoRaise(True)
        self.side_drawer_close.clicked.connect(self._close_side_drawer)
        self.side_drawer_close.setVisible(False)
        self.hsplit.addWidget(self.side)
        self.hsplit.setStretchFactor(1, 1)
        self.hsplit.setSizes([260, 1000])

    # ------------------------------------------------------------------ log + status | ZH: ------------------------------------------------------------------ 日志+状态
    def _build_log_panel(self):
        self.logframe = QFrame()
        self.logframe.setObjectName("log")
        ll = QVBoxLayout(self.logframe)
        ll.setContentsMargins(8, 2, 8, 8)
        ll.setSpacing(1)
        head = QHBoxLayout()
        head.setSpacing(4)
        head.addWidget(self._label(_tr("msg.ded698ae1e7e"), "panelTab"))
        self.log_filter = QComboBox()
        self.log_filter.addItems([_tr("msg.778fc8f99453"), _tr("msg.7da9db841b34")])
        self.log_filter.currentIndexChanged.connect(self._rebuild_log_view)
        head.addWidget(self.log_filter)
        head.addStretch(1)
        self.log_unread = self._label("", "tiny")
        head.addWidget(self.log_unread)
        for text, tip, cb in ((_tr("msg.4edd1d00875d"), _tr("msg.8f0e75da63ef"), self._copy_log),
                              (_tr("msg.188896795f1d"), _tr("msg.1bc914a3714a"), self._export_log),
                              (_tr("msg.84fcd70d4280"), _tr("msg.8cc29e850a05"), self._clear_log),
                              (_tr("msg.5d5815647c76"), _tr("ui.log.collapse_panel"), self._toggle_log)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda checked=False, c=cb: c())
            head.addWidget(b)
        ll.addLayout(head)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(4000)
        self.log.setMinimumHeight(28)
        ll.addWidget(self.log, 1)
        self.vsplit.addWidget(self.logframe)
        # ZH: 折叠后的输出条保留未读数与恢复入口；只有输出时才显示，不虚构终端等栏目。
        # EN: The collapsed output bar keeps the unread count and a restore entry; it only appears for output and invents no terminal columns.
        self.logbar = QFrame()
        self.logbar.setObjectName("logBar")
        self.logbar.setFixedHeight(26)
        lb = QHBoxLayout(self.logbar)
        lb.setContentsMargins(8, 0, 6, 0)
        lb.setSpacing(4)
        lb.addWidget(self._label(_tr("msg.ded698ae1e7e"), "panelTab"))
        self.logbar_label = ElidedLabel(_tr("ui.log.no_unread"))
        self.logbar_label.setObjectName("small")
        lb.addWidget(self.logbar_label, 1)
        self.log_show_btn = QPushButton(_tr("ui.log.show_panel"))
        self.log_show_btn.setToolTip(_tr("ui.log.show_panel"))
        self.log_show_btn.setAccessibleName(_tr("ui.log.show_panel"))
        self.log_show_btn.clicked.connect(self._toggle_log)
        lb.addWidget(self.log_show_btn)
        self.logbar.setVisible(False)
        self.vsplit.addWidget(self.logbar)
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

        def add_item(name, text="—"):
            # ZH: 状态栏条目按名字保存，便于保留既有语义与测试引用。
            # EN: Status items are kept by name so existing semantics and test references remain intact.
            lab = QLabel(text)
            lab.setObjectName("sb_" + name)
            sb.addWidget(lab)
            self.sb_items[name] = lab
            return lab

        # ZH: 左组优先目标、来源、运行状态（含数据年龄/异常）、录制与常驻更新；右组放协议/速率细节、温度和主题。
        # EN: Left group prioritises target, source, run state (with data age/anomalies), recording and the permanent update chip; right group holds protocol/rate details, temperature and theme.
        for name in ("board", "source", "proto"):
            add_item(name)
        self.sb_state = QLabel(_tr("msg.b796f2d4ca85"))
        self.sb_state.setObjectName("sb_state")
        sb.addWidget(self.sb_state)
        add_item("record")
        sb.addStretch(1)
        for name in ("mode", "request", "rate", "recv", "draw", "gap"):
            add_item(name)
        self.sb_temp = QPushButton(_tr("msg.689ec7aa8099"))
        self.sb_temp.setFlat(True)
        self.sb_temp.setToolTip(_tr("msg.296ca7eaf617"))
        self.sb_temp.clicked.connect(lambda: self._set_page(PAGE_HEALTH))
        sb.addWidget(self.sb_temp)
        # ZH: 主题不再常驻底栏；保留隐藏对象仅兼容旧引用/内部文本更新。
        # EN: Theme is no longer permanent in the status bar; keep a hidden object only for legacy references/internal text updates.
        self.sb_theme = QPushButton(_tr("msg.e848ddd48253"))
        self.sb_theme.setFlat(True)
        self.sb_theme.clicked.connect(self._open_theme_picker)
        self.sb_theme.setVisible(False)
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
        self.stack.addWidget(self._build_board_center_page())
        # ZH: 空工作区页只作为“所有视图都关闭”后的可恢复占位，不在十个页面编号内。
        # EN: The empty workspace page is only a recoverable placeholder after every view closes; it is outside the ten page indices.
        self.empty_index = self.stack.addWidget(self._build_empty_workspace())

    def _build_board_center_page(self):
        "ZH: 板卡中心（稳定视图 ID boards，追加在扩展页之后，不新增活动栏图标）。 EN: Boards (stable view ID boards, appended after extensions; no extra activity-rail icon)."
        self.board_center_page = BoardCenterPage(self)
        return self.board_center_page

    def _build_empty_workspace(self):
        page = QWidget()
        page.setObjectName("emptyWorkspace")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(32, 24, 32, 24)
        lay.setSpacing(8)
        lay.addStretch(1)
        lay.addWidget(self._label(_tr("ui.workspace.empty_title"), "heading"))
        body = self._label(_tr("ui.workspace.empty_body"), "")
        body.setWordWrap(True)
        body.setMaximumWidth(680)
        lay.addWidget(body)
        self.empty_target = self._label("", "summary")
        self.empty_target.setWordWrap(True)
        lay.addWidget(self.empty_target)
        row = QHBoxLayout()
        self.empty_sim_btn = QPushButton(_tr("ui.board.welcome"))
        self.empty_sim_btn.setObjectName("primary")
        self.empty_sim_btn.setToolTip(_tr("ui.board.welcome_tip"))
        self.empty_sim_btn.clicked.connect(lambda checked=False: self._open_board_center())
        row.addWidget(self.empty_sim_btn)
        self.empty_restore_btn = QPushButton(_tr("ui.workspace.restore_last"))
        self.empty_restore_btn.clicked.connect(self._reopen_closed_view)
        row.addWidget(self.empty_restore_btn)
        self.empty_open_btn = QToolButton()
        self.empty_open_btn.setText(_tr("ui.workspace.open_view"))
        self.empty_open_btn.setAccessibleName(_tr("ui.workspace.open_view"))
        self.empty_open_btn.setToolTip(_tr("ui.workspace.empty_body"))
        self.empty_open_btn.setPopupMode(QToolButton.InstantPopup)
        self.empty_open_btn.setMenu(self._build_empty_open_menu())
        row.addWidget(self.empty_open_btn)
        row.addStretch(1)
        lay.addLayout(row)
        hint = self._label(_tr("ui.workspace.tab_help_hint"), "tiny")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addStretch(1)
        return page

    def _build_empty_open_menu(self):
        "ZH: 空工作区“打开视图”菜单：按稳定 ID 遍历全部页面并走统一导航入口。 EN: Empty-workspace Open View menu: iterate all pages by stable ID through the unified navigation entry."
        menu = QMenu(self.empty_open_btn)
        for vid in VIEW_ORDER:
            act = menu.addAction(WORKSPACE_TITLES[VIEW_PAGE[vid]])
            act.setData(vid)
            act.triggered.connect(lambda checked=False, v=vid: self._set_page(VIEW_PAGE[v]))
        return menu

    def _build_welcome(self):
        "ZH: 欢迎页按参考的留白与左右两组内容组织：左侧开始/打开记录/连接/模拟/示例，右侧真实最近记录与底部语言提示。 EN: Welcome page follows the reference spacing and two content groups: Start/Open Record/Connect/Simulate/Example on the left, real Recent Records and language tips below."
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(36, 24, 36, 20)
        lay.setSpacing(12)
        self.welcome_layout = lay
        self.welcome_header = QHBoxLayout()
        self.welcome_header.setSpacing(16)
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
        intro = self._label(_tr("msg.18ca3608bfc3"), "small")
        intro.setWordWrap(True)
        intro.setMaximumWidth(920)
        self.welcome_intro = intro
        lay.addWidget(intro)
        columns = QHBoxLayout()
        columns.setSpacing(44)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.welcome_start_label = self._label(_tr("ui.welcome.start"), "heading")
        left.addWidget(self.welcome_start_label)
        left.addSpacing(4)
        self.welcome_buttons = []
        actions = [(_tr("ui.board.welcome"), "play", self._experience_offline, _tr("ui.board.welcome_tip")),
                   (_tr("ui.welcome.open_record_action"), "records", self._open_record_dialog, _tr("msg.67b2b59e0f63")),
                   (_tr("ui.welcome.connect_action"), "devices", self._open_device_dialog, _tr("msg.d0386f8d96bb"))]
        for title, ic, cb, tip in actions:
            b = QPushButton(title)
            b.setObjectName("welcomeAction")
            b.setProperty("icon_name", ic)
            b.setIcon(icon(ic, self.colors.get("text", "#222222")))
            b.setIconSize(QSize(18, 18))
            b.setToolTip(tip)
            b.setAccessibleName(title)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda checked=False, c=cb: c())
            left.addWidget(b)
            self.welcome_buttons.append(b)
        self.welcome_add_sim = QToolButton()
        self.welcome_add_sim.setObjectName("welcomeAction")
        self.welcome_add_sim.setProperty("icon_name", "chip")
        self.welcome_add_sim.setIcon(icon("chip", self.colors.get("text", "#222222")))
        self.welcome_add_sim.setIconSize(QSize(18, 18))
        self.welcome_add_sim.setText(_tr("ui.board.adv"))
        self.welcome_add_sim.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.welcome_add_sim.setPopupMode(QToolButton.InstantPopup)
        self.welcome_add_sim.setToolTip(_tr("ui.board.adv_menu.tip"))
        self.welcome_add_sim.setAccessibleName(_tr("ui.board.adv"))
        sim_menu = QMenu(self.welcome_add_sim)
        for label, preset in ((_tr("msg.521946ca0df8"), "l1_usb1"), (_tr("msg.081b0b0c8487"), "l1_usb2"),
                              (_tr("msg.3cab369e23b0"), "l1_dual"), (_tr("msg.506ed6298441"), "l1_b"),
                              (_tr("msg.cf53ca709702"), "sim23"), (_tr("msg.7a3cd59d7ef4"), "sim24"),
                              (_tr("msg.693fd3baafc9"), "sim32"), ("SIM · 100×100", "sim100"),
                              (_tr("msg.929e3ef0b559"), "l1_old")):
            act = sim_menu.addAction(label)
            act.triggered.connect(lambda checked=False, p=preset: self._add_sim_preset(p))
        self.welcome_add_sim.setMenu(sim_menu)
        left.addWidget(self.welcome_add_sim)
        self.welcome_buttons.append(self.welcome_add_sim)
        self.welcome_examples = QToolButton()
        self.welcome_examples.setObjectName("welcomeAction")
        self.welcome_examples.setProperty("icon_name", "folder")
        self.welcome_examples.setIcon(icon("folder", self.colors.get("text", "#222222")))
        self.welcome_examples.setIconSize(QSize(18, 18))
        self.welcome_examples.setText(_tr("ui.welcome.examples_action"))
        self.welcome_examples.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.welcome_examples.setPopupMode(QToolButton.InstantPopup)
        self.welcome_examples.setToolTip(_tr("msg.9950ff540d34"))
        self.welcome_examples.setAccessibleName(_tr("ui.welcome.examples_action"))
        ex_menu = QMenu(self.welcome_examples)
        for nm, fn in ((_tr("msg.5181316d90b6"), "dialogue.bin"), (_tr("msg.638b70041b8d"), "sim_2x3_both.bin"),
                       (_tr("msg.5b1268fc8c6f"), "sim_24x40_both.bin")):
            act = ex_menu.addAction(nm)
            act.setToolTip(_tr("msg.c46897c4eeef") + fn + _tr("msg.59cb97b40780"))
            act.triggered.connect(lambda checked=False, f=fn: self.open_demo_named(f))
        self.welcome_examples.setMenu(ex_menu)
        left.addWidget(self.welcome_examples)
        self.welcome_buttons.append(self.welcome_examples)
        left.addStretch(1)
        right = QVBoxLayout()
        right.setSpacing(4)
        self.welcome_recent_label = self._label(_tr("ui.welcome.recent"), "heading")
        right.addWidget(self.welcome_recent_label)
        self.welcome_recent = QListWidget()
        self.welcome_recent.setObjectName("welcomeRecent")
        self.welcome_recent.setMinimumHeight(150)
        self.welcome_recent.setMaximumHeight(320)
        self.welcome_recent.setWordWrap(True)
        self.welcome_recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.welcome_recent.itemDoubleClicked.connect(self._recent_record_activated)
        self.welcome_recent.setToolTip(_tr("ui.welcome.recent_tip"))
        right.addWidget(self.welcome_recent, 1)
        self.welcome_recent_note = self._label(_tr("ui.welcome.recent_tip"), "small")
        self.welcome_recent_note.setWordWrap(True)
        right.addWidget(self.welcome_recent_note)
        right.addStretch(1)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        lay.addLayout(columns, 1)
        note = self._label(_tr("msg.17ea95bda99d"), "small")
        note.setWordWrap(True)
        self.welcome_note = note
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
        # ZH: 摘要（省略显示、悬停可读全文）与方向/回放操作、帮助图标并为一行。
        # EN: The summary (elided with full tooltip), mode/replay actions and help icon share one row.
        _hm_stats_text = _tr("msg.77666972ba6d")
        self.hm_stats = ElidedLabel(_hm_stats_text)
        # ZH: 自绘省略标签注册显式消息绑定，语言切换时默认摘要也能即时重译。
        # EN: Register an explicit message binding for the custom elided label so even the default summary retranslates immediately.
        _i18n.record_translated_binding(self.hm_stats, "text", None, _hm_stats_text)
        self.hm_stats.setObjectName("small")
        bar.addWidget(self.hm_stats, 1)
        # ZH: 模拟板空闲时的可见“开始仿真”入口；实板继续使用顶栏“开始采集”，两者互不冒充。 EN: Visible Start simulation entry for an idle simulator; real boards keep the top Start acquisition button and never cross-trigger.
        self.hm_sim_start_btn = QPushButton(_tr("ui.board.start"))
        self.hm_sim_start_btn.setObjectName("primary")
        self.hm_sim_start_btn.setToolTip(_tr("ui.board.start_tip"))
        self.hm_sim_start_btn.setAccessibleName(_tr("ui.board.start"))
        self.hm_sim_start_btn.clicked.connect(lambda checked=False: self._wb_start_capture("sim"))
        self.hm_sim_start_btn.setVisible(False)
        bar.addWidget(self.hm_sim_start_btn)
        # ZH: 当前板空闲/实板时，后台模拟采集仍要有清晰且带快照二次核对的停止入口。 EN: When the current board is idle or real, background simulator captures still need a clear stop entry with snapshot re-confirmation.
        self.hm_bg_stop_btn = QToolButton()
        self.hm_bg_stop_btn.setObjectName("stopAll")
        self.hm_bg_stop_btn.setText(_tr("ui.capture.stop_all"))
        self.hm_bg_stop_btn.setToolTip(_tr("ui.capture.stop_all_tip"))
        self.hm_bg_stop_btn.setAccessibleName(_tr("ui.capture.stop_all"))
        self.hm_bg_stop_btn.setVisible(False)
        self.hm_bg_stop_btn.clicked.connect(lambda checked=False: self._show_stop_all_menu(real_only=False))
        bar.addWidget(self.hm_bg_stop_btn)
        self.hm_sim_info = ElidedLabel("")
        self.hm_sim_info.setObjectName("tiny")
        self.hm_sim_info.setVisible(False)
        self.hm_sim_info.setMaximumWidth(520)
        bar.addWidget(self.hm_sim_info, 0)
        self.hm_help_btn = QToolButton()
        self.hm_help_btn.setObjectName("linkIcon")
        self.hm_help_btn.setProperty("icon_name", "help")
        self.hm_help_btn.setAutoRaise(True)
        self.hm_help_btn.setIconSize(QSize(16, 16))
        self.hm_help_btn.setFixedSize(26, 26)
        self.hm_help_btn.setToolTip(_tr("msg.335eb79e60ab"))
        self.hm_help_btn.setAccessibleName(_tr("msg.9be774c9f42e"))
        self.hm_help_btn.clicked.connect(self._context_help)
        bar.addWidget(self.hm_help_btn)
        # ZH: 13：热图随时打开只读板端原始 12×12 诊断（未接灰显；不发命令、不改映射）。 EN: 13: open the read-only raw board 12×12 diagnostics from the heatmap at any time (unused greyed; no commands, no mapping changes).
        self.hm_raw_btn = QToolButton()
        self.hm_raw_btn.setObjectName("boardRawBtn")
        self.hm_raw_btn.setAutoRaise(True)
        self.hm_raw_btn.setText(_tr("ui.board_raw.button"))
        self.hm_raw_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.hm_raw_btn.setToolTip(_tr("ui.board_raw.menu.tip"))
        self.hm_raw_btn.setAccessibleName(_tr("ui.board_raw.menu"))
        self.hm_raw_btn.clicked.connect(lambda checked=False: self._open_board_raw_dialog())
        bar.addWidget(self.hm_raw_btn)
        # ZH: 08：热图“…”进入导出向导，预填当前帧或选中测点；不常驻占用页面空间。
        self.hm_csv_btn = QToolButton()
        self.hm_csv_btn.setObjectName("linkIcon")
        self.hm_csv_btn.setProperty("icon_name", "more")
        self.hm_csv_btn.setAutoRaise(True)
        self.hm_csv_btn.setIcon(icon("more", self.colors.get("text", "#222222")))
        self.hm_csv_btn.setIconSize(QSize(16, 16))
        self.hm_csv_btn.setToolTip(_tr("ui.csv.menu.tip"))
        self.hm_csv_btn.setAccessibleName(_tr("ui.csv.menu"))
        self.hm_csv_btn.setPopupMode(QToolButton.InstantPopup)
        _csv_menu = QMenu(self.hm_csv_btn)
        _a = _csv_menu.addAction(_tr("ui.csv.content.frame"))
        _a.triggered.connect(lambda checked=False: self._open_csv_export("frame"))
        _a = _csv_menu.addAction(_tr("ui.csv.content.points"))
        _a.triggered.connect(lambda checked=False: self._open_csv_export("points"))
        _a = _csv_menu.addAction(_tr("ui.csv.content.full_array"))
        _a.triggered.connect(lambda checked=False: self._open_csv_export("full"))
        self.hm_csv_btn.setMenu(_csv_menu)
        bar.addWidget(self.hm_csv_btn)
        self.hm_inspect_toggle = QToolButton()
        self.hm_inspect_toggle.setObjectName("detailsToggle")
        self.hm_inspect_toggle.setProperty("icon_name", "panel")
        self.hm_inspect_toggle.setIcon(icon("panel", self.colors.get("text", "#222222")))
        self.hm_inspect_toggle.setIconSize(QSize(16, 16))
        self.hm_inspect_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.hm_inspect_toggle.setText(_tr("ui.heat.details"))
        self.hm_inspect_toggle.setToolTip(_tr("ui.heat.details_tip"))
        self.hm_inspect_toggle.setAccessibleName(_tr("ui.heat.details_tip"))
        self.hm_inspect_toggle.setCheckable(True)
        self.hm_inspect_toggle.toggled.connect(self._toggle_inspector)
        bar.addWidget(self.hm_inspect_toggle)
        v.addLayout(bar)
        body = QHBoxLayout()
        body.setSpacing(0)
        self.heat = HeatmapWidget()
        self.heat.cellChanged.connect(self._heat_cell_changed)
        self.heat.setToolTip(_tr("ui.workspace.zoom_hint"))
        self.heat.setAccessibleName(_tr("msg.66606228cf51"))
        self.heat.setAccessibleDescription(_tr("ui.workspace.zoom_hint"))
        body.addWidget(self.heat, 1)
        det = QFrame()
        det.setObjectName("details")
        dl = QVBoxLayout(det)
        dl.setContentsMargins(12, 8, 8, 8)
        dl.setSpacing(3)
        self.hm_inspect_title = self._label(_tr("msg.59621bf03b6d"), "small")
        self.hm_inspect_title.setWordWrap(True)
        dl.addWidget(self.hm_inspect_title)
        # ZH: 矮窗口下矩阵说明从底部移到这里，展开详情即可查看；常规高度不额外占用详情空间。
        # EN: At short heights the matrix note moves here from the bottom so opening Details reveals it; at regular heights it does not add extra detail clutter.
        self.hm_matrix_note = self._label("", "tiny")
        self.hm_matrix_note.setWordWrap(True)
        self.hm_matrix_note.setVisible(False)
        dl.addWidget(self.hm_matrix_note)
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
        b = QPushButton(_tr("ui.heat.view_trend"))
        b.clicked.connect(lambda: self._set_page(PAGE_TREND))
        dl.addWidget(b)
        self.hm_help = self._label(_tr("msg.0ed294b03d62"), "tiny")
        self.hm_help.setWordWrap(True)
        dl.addWidget(self.hm_help)
        # ZH: 检查器放入纵向滚动区，矮窗口下不裁切/重叠；小屏默认收起，可由摘要行“详情”重新展开。
        # EN: The inspector lives in a vertical scroll area so short windows never clip or overlap; it starts collapsed on small screens and the Details toggle reopens it.
        self.hm_inspect_scroll = QScrollArea()
        self.hm_inspect_scroll.setObjectName("detailsScroll")
        self.hm_inspect_scroll.setWidgetResizable(True)
        self.hm_inspect_scroll.setFrameShape(QFrame.NoFrame)
        self.hm_inspect_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.hm_inspect_scroll.setMinimumWidth(236)
        self.hm_inspect_scroll.setMaximumWidth(300)
        self.hm_inspect_scroll.setWidget(det)
        body.addWidget(self.hm_inspect_scroll)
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
        # ZH: 矮窗口下坏点数量使用独立的页脚标签，避免与矩阵说明或色标底部挤在一起。
        # EN: At short heights the bad-pixel count uses its own footer label so it never crowds the matrix note or the colour-bar footer.
        self.hm_bad = self._label("", "tiny")
        self.hm_bad.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.hm_bad.setVisible(False)
        controls.addWidget(self.hm_bad)
        self.hm_caption = self._label("", "tiny")
        controls.addWidget(self.hm_caption)
        v.addLayout(controls)
        self.heat.resized.connect(self._arrange_heat_footer)
        return page

    def _build_trend_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        _tr_row = QHBoxLayout()
        self.tr_sel_label = self._label(_tr("msg.a5aed04f25c4"), "summary")
        _tr_row.addWidget(self.tr_sel_label, 1)
        self.tr_csv_btn = QToolButton()
        self.tr_csv_btn.setObjectName("linkIcon")
        self.tr_csv_btn.setProperty("icon_name", "more")
        self.tr_csv_btn.setAutoRaise(True)
        self.tr_csv_btn.setIcon(icon("more", self.colors.get("text", "#222222")))
        self.tr_csv_btn.setIconSize(QSize(16, 16))
        self.tr_csv_btn.setToolTip(_tr("ui.csv.menu.tip"))
        self.tr_csv_btn.setAccessibleName(_tr("ui.csv.menu"))
        self.tr_csv_btn.setPopupMode(QToolButton.InstantPopup)
        _tr_csv_menu = QMenu(self.tr_csv_btn)
        _a = _tr_csv_menu.addAction(_tr("ui.csv.content.points"))
        _a.triggered.connect(lambda checked=False: self._open_csv_export("points"))
        _a = _tr_csv_menu.addAction(_tr("ui.csv.content.frame"))
        _a.triggered.connect(lambda checked=False: self._open_csv_export("frame"))
        _a = _tr_csv_menu.addAction(_tr("ui.csv.content.full_array"))
        _a.triggered.connect(lambda checked=False: self._open_csv_export("full"))
        self.tr_csv_btn.setMenu(_tr_csv_menu)
        _tr_row.addWidget(self.tr_csv_btn)
        v.addLayout(_tr_row)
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
        # ZH: 10/13：校准页也可进入端口接线映射编辑器（草稿/校验/应用均需用户确认）。 EN: 10/13: the calibration page also opens the port wiring editor (draft/validation/apply all require user confirmation).
        b = QPushButton(_tr("ui.wiring.menu"))
        b.setObjectName("calWiringBtn")
        b.setToolTip(_tr("ui.wiring.menu.tip"))
        b.clicked.connect(lambda checked=False: self._open_wiring_editor())
        row.addWidget(b)
        row.addStretch(1)
        row.addWidget(QLabel(_tr("msg.05df4280de65")))
        self.cal_method = QComboBox()
        self.cal_method.addItem(_tr("msg.25a3aba295f1"), "pchip")
        self.cal_method.addItem(_tr("msg.0198949a9ce5"), "linear")
        row.addWidget(self.cal_method)
        self.cal_method.currentIndexChanged.connect(self._cal_method_changed)
        v.addLayout(row)
        self.cal_summary = self._label(_tr("msg.2b01a67352be"), "summary")
        self.cal_summary.setWordWrap(True)
        v.addWidget(self.cal_summary)
        self.cal_msg = self._label("", "small")
        self.cal_msg.setWordWrap(True)
        v.addWidget(self.cal_msg)
        # ZH: 任务04：标定页嵌入“当前绑定 + 传感器库”组件；原有摘要/详情保留以兼容旧流程与测试。 EN: Task 04: embed Current binding + Sensor library in Calibration; keep legacy summary/detail for old flows and tests.
        self.sensor_library_panel = attach_sensor_library(self)
        v.addWidget(self.sensor_library_panel, 2)
        self.cal_detail = QPlainTextEdit()
        self.cal_detail.setReadOnly(True)
        self.cal_detail.setMinimumHeight(48)
        self.cal_detail.setMaximumHeight(100)
        v.addWidget(self.cal_detail, 0)
        v.addWidget(self._label(_tr("msg.d6dccd200755"), "tiny"))
        return page

    def _build_records_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        row = QHBoxLayout()
        b = QPushButton(_tr("msg.f077fff10e94"))
        b.clicked.connect(self._open_record_dialog)
        row.addWidget(b)
        b = QPushButton(_tr("msg.bd0dfb65309e"))
        b.clicked.connect(self._refresh_recent_records)
        row.addWidget(b)
        b = QPushButton(_tr("ui.rec.menu.save")); b.setObjectName("primary")
        b.clicked.connect(lambda checked=False: self._save_recording_command())
        row.addWidget(b)
        b = QPushButton(_tr("ui.rec.save_as.menu"))
        b.clicked.connect(lambda checked=False: self._save_as_record_command())
        row.addWidget(b)
        b = QPushButton(_tr("ui.csv.menu"))
        b.setToolTip(_tr("ui.csv.menu.tip"))
        b.clicked.connect(lambda checked=False: self._open_csv_export("full"))
        row.addWidget(b)
        b = QPushButton(_tr("ui.rec.menu.import_history"))
        b.clicked.connect(self._import_history_dialog)
        row.addWidget(b)
        b = QPushButton(_tr("ui.rec.menu.clear_recent"))
        b.clicked.connect(self._clear_recent_records)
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
        hint = self._label(_tr("ui.rec.timeline_hint"), "small")
        hint.setWordWrap(True)
        v.addWidget(hint)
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
        self.health_title = self._label(_tr("msg.de62d2da5d06"), "summary")
        v.addWidget(self.health_title)
        hrow = QHBoxLayout()
        self.health_board_btn = QPushButton(_tr("ui.board.health.view"))
        self.health_board_btn.setObjectName("link")
        self.health_board_btn.setToolTip(_tr("ui.board.context.view"))
        self.health_board_btn.clicked.connect(self._view_current_board_intro)
        hrow.addWidget(self.health_board_btn, 0, Qt.AlignLeft)
        hrow.addStretch(1)
        v.addLayout(hrow)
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
        self.fw_device_label = self._label(_tr("msg.7cd8dfb23fa9"), "summary")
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
        self._inspect_override = None

    def _toggle_inspector(self, checked=False):
        "ZH: 摘要行“详情”开关：显式显示或隐藏检查器（只影响界面，不切板/不发命令）。 EN: The summary-row Details toggle explicitly shows or hides the inspector (UI only; no board or command changes)."
        self._inspect_override = bool(checked)
        self._arrange()

    def _save_alert_settings(self, *a):
        s = self.settings
        s.setValue("temp_alert_on", "1" if self.hw_alert_enable.isChecked() else "0")
        s.setValue("temp_alert_c", self.hw_threshold.value())
        s.setValue("temp_alert_s", self.hw_duration.value())
        s.setValue("temp_alert_hyst", self.hw_hyst.value())
        s.sync()

    def _bind_shortcuts(self):
        "ZH: 全局快捷键只注册一次；菜单只显示提示。Ctrl+Tab 循环、Ctrl+W 关闭保留，其余来自统一命令表。 EN: Global shortcuts are registered once and only hinted in menus; Ctrl+Tab cycling and Ctrl+W close remain, the rest come from the shared command table."
        self.shortcuts = []
        pairs = []
        for cid, seq in WB.SHORTCUT_COMMANDS:
            cmd = WB.COMMANDS.get(cid)
            if cmd is not None and cmd.callback is not None:
                if cid in ("view.font_increase", "view.font_decrease", "view.font_reset"):
                    # ZH: 可编辑控件/模态框/输入法编辑中不抢字号快捷键。 EN: Never steal font shortcuts while an editable control, modal dialog or IME edit has focus.
                    pairs.append((seq, lambda c=cmd: (None if (self._editable_focus() or self._shortcut_modal_blocked()) else c.callback(self))))
                else:
                    pairs.append((seq, lambda c=cmd: c.callback(self)))
        pairs.extend([
            ("Ctrl+Tab", lambda: self._mru_step(1)),
            ("Ctrl+Shift+Tab", lambda: self._mru_step(-1)),
            ("Ctrl+W", self._close_active_view),
        ])
        seen = set()
        for seq, cb in pairs:
            key = QKeySequence(seq).toString()
            if key in seen:
                continue
            seen.add(key)
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(cb)
            self.shortcuts.append(sc)

    def _shortcut_modal_blocked(self) -> bool:
        "ZH: 模态对话框打开时页签快捷键保持安静。 EN: Tab shortcuts stay quiet while a modal dialog is open."
        try:
            return QApplication.activeModalWidget() is not None
        except Exception:
            return False

    def _editable_focus(self) -> bool:
        "ZH: 输入控件正在编辑时 Ctrl+W 保留给文本编辑，不关闭页签。 EN: While an editable control has focus, Ctrl+W belongs to text editing and does not close a tab."
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit):
            return True
        if isinstance(fw, (QPlainTextEdit, QTextEdit)):
            return not fw.isReadOnly()
        if isinstance(fw, QAbstractSpinBox):
            return True
        if isinstance(fw, QComboBox):
            return bool(fw.isEditable())
        return False

    def _end_mru_cycle(self):
        "ZH: 松开 Ctrl 或窗口失焦时结束本次最近使用循环；不依赖计时窗口。 EN: End the recent-use cycle when Ctrl is released or the window loses activation; no time window is used."
        self._mru_cycle = None
        self._mru_cycling = False

    def _mru_step(self, step: int) -> None:
        "ZH: Ctrl+Tab/Ctrl+Shift+Tab：本次 Ctrl 按住期间按最近使用顺序循环；新的完整快捷键总是先到最近另一个页面，按住多次 Tab 再遍历其余页面。 EN: Ctrl+Tab/Ctrl+Shift+Tab cycle the recent-use order while Ctrl stays held; a fresh complete shortcut first moves to the second-most-recent page and repeated Tabs traverse the rest."
        if self._shortcut_modal_blocked():
            return
        model = self._workspace_model
        active = model.active
        if not active or len(model.mru) < 2:
            return
        cyc = getattr(self, "_mru_cycle", None)
        if cyc and active == cyc["order"][cyc["pos"]]:
            order = cyc["order"]
            pos = (cyc["pos"] + (1 if step >= 0 else -1)) % len(order)
        else:
            order = list(model.mru)
            if active in order:
                order.remove(active)
            order.insert(0, active)
            if len(order) < 2:
                return
            pos = 1
        vid = order[pos]
        cyc = {"order": list(order), "pos": pos}
        self._mru_cycling = True
        try:
            self._set_page(VIEW_PAGE[vid])
        finally:
            self._mru_cycling = False
            self._mru_cycle = cyc

    def _cycle_visual(self, step: int) -> None:
        "ZH: Ctrl+PageDown/PageUp 按页签显示顺序循环（包含固定项）。 EN: Ctrl+PageDown/PageUp cycle the visual tab order, including pinned views."
        if self._shortcut_modal_blocked():
            return
        ids = self._workspace_model.open_ids
        if not ids:
            return
        active = self._workspace_model.active
        pos = ids.index(active) if active in ids else (0 if step > 0 else len(ids) - 1)
        target = ids[(pos + (1 if step > 0 else -1)) % len(ids)]
        self._set_page(VIEW_PAGE[target])

    def _close_active_view(self):
        "ZH: Ctrl+W 关闭当前普通页；固定项或文本编辑焦点下不动页签。 EN: Ctrl+W closes the active ordinary tab; pinned tabs and editable-text focus are left alone."
        if self._shortcut_modal_blocked() or self._editable_focus():
            return
        model = self._workspace_model
        vid = model.active
        if vid and vid not in model.pinned:
            self.workspace.request_close(vid)

    def _reopen_closed_view(self):
        "ZH: Ctrl+Shift+T 恢复最近关闭的视图并经统一导航入口激活。 EN: Ctrl+Shift+T restores the most recently closed view and activates it through the unified navigation entry."
        if self._shortcut_modal_blocked():
            return
        self.workspace.restore_last_closed()

    def _refresh_font_scale_ui(self) -> None:
        """ZH: 应用当前字号比例到固定高度、欢迎标题、侧栏上限、自绘控件与下拉留位；不改数据、量程、图表缩放或录制状态。 EN: Apply the current font scale to fixed heights, welcome title, sidebar ceiling, custom widgets and dropdown reservations without touching data, ranges, chart zoom or recording."""
        pct = FS.normalize_percent(getattr(self, "font_scale", 100))
        try:
            QApplication.instance().setProperty("arFontScalePercent", pct)
        except Exception:
            pass
        try:
            if hasattr(self, "statusbar"):
                self.statusbar.setFixedHeight(FS.scaled_px(24, pct))
            if hasattr(self, "logbar"):
                self.logbar.setFixedHeight(FS.scaled_px(26, pct))
            if hasattr(self, "welcome_title"):
                self.welcome_title.setStyleSheet(f"font-size:{22 * pct / 100:g}pt;font-weight:600;background:transparent;")
            if hasattr(self, "side"):
                self.side.setMaximumWidth(FS.scaled_px(360, pct))
            if hasattr(self, "timeline") and hasattr(self.timeline, "apply_font_scale"):
                self.timeline.apply_font_scale(pct)
            if hasattr(self, "rate_editor"):
                self.rate_editor.apply_font_scale(pct)
            if getattr(self, "_wiring_dialog", None) is not None:
                try:
                    self._wiring_dialog.panel.apply_theme(self.colors, pct)
                except Exception:
                    pass
            try:
                from . import tooltip as _tt
                ctrl = _tt.active_controller()
                if ctrl is not None and hasattr(ctrl, "apply_font_scale"):
                    ctrl.apply_font_scale(pct)
            except Exception:
                pass
            if hasattr(self, "board_center_page"):
                self.board_center_page.apply_theme(self.colors)
        except Exception:
            pass
        try:
            DD.refresh_dropdown_layouts(self, pct)
        except Exception:
            pass
        try:
            if hasattr(self, "workspace"):
                self._arrange_rail()
        except Exception:
            pass

    def _font_scale_can_step(self, delta: int) -> bool:
        "ZH: 当前比例是否还能按预设增减。 EN: Whether the current scale can step within presets."
        steps = 1 if int(delta) > 0 else (-1 if int(delta) < 0 else 0)
        return FS.can_step(getattr(self, "font_scale", 100), steps)

    def _set_font_scale(self, percent, *, persist: bool = True) -> int:
        """ZH: 设置界面字号（始终从基准 QSS 重新计算，绝不累计乘算）；可选立即保存。 EN: Set the interface font scale (always recomputed from the base stylesheet, never multiplied cumulatively); optionally persists immediately."""
        val = FS.normalize_percent(percent)
        self.font_scale = val
        try:
            QApplication.instance().setProperty("arFontScalePercent", val)
        except Exception:
            pass
        self._apply_theme(self.theme_id, persist=False)
        if persist:
            try:
                self.settings.setValue(FS.SETTINGS_KEY, str(val))
                self.settings.sync()
                try:
                    no_error = QSettings.NoError
                except Exception:
                    no_error = QSettings.Status.NoError
                status = self.settings.status() if hasattr(self.settings, "status") else no_error
                if status != no_error:
                    self._log("WARN", _tr("ui.prefs.font"), "QSettings status: " + str(status))
            except Exception as exc:
                self._log("WARN", _tr("ui.prefs.font"), str(exc))
        return val

    def _font_scale_step(self, delta: int) -> int:
        """ZH: 按预设档位增大/减小字号并立即保存；从当前比例经预设步进，不是逐次乘法。 EN: Increase/decrease the scale by preset steps and persist immediately; stepped from the current preset, never multiplicative."""
        steps = 1 if int(delta) > 0 else (-1 if int(delta) < 0 else 0)
        new = FS.step_percent(getattr(self, "font_scale", 100), steps)
        if new == getattr(self, "font_scale", 100):
            return int(self.font_scale)
        return self._set_font_scale(new, persist=True)

    def _font_scale_reset(self) -> int:
        "ZH: 恢复默认 100% 界面字号并立即保存。 EN: Reset the interface font scale to 100% and persist immediately."
        return self._set_font_scale(FS.DEFAULT_FONT_SCALE, persist=True)

    def _shortcut_in_textbox(self):
        fw = QApplication.focusWidget()
        return isinstance(fw, (QLineEdit, QPlainTextEdit, QTextBrowser)) or \
               (hasattr(fw, "parent") and fw is not None and isinstance(fw.parent(), (QLineEdit, QPlainTextEdit)))

    def _write_theme_setting(self, key: str) -> tuple:
        """ZH: 只写一次主题模式并同步，显式核对异常与 QSettings.status；失败返回 (False, 说明)。 EN: Write the theme mode once and sync, checking exceptions and QSettings.status; returns (False, reason) on failure."""
        try:
            self.settings.setValue("theme", str(key))
            self.settings.sync()
            try:
                no_error = QSettings.NoError
            except Exception:
                no_error = QSettings.Status.NoError
            status = self.settings.status() if hasattr(self.settings, "status") else no_error
            if status != no_error:
                return False, "QSettings status: " + str(status)
        except Exception as exc:
            return False, type(exc).__name__ + ": " + str(exc)
        return True, ""

    def _preview_theme_candidate(self, key: str, origin_key=None) -> dict:
        """ZH: 在选择器中试色：只走不落盘的固定揭色；保留打开时的原始模式 O，取消时由协调器反向处理。 EN: Preview a theme from the picker through the non-persisting fixed reveal; the coordinator keeps original mode O for reverse cancel."""
        key = str(key or "")
        origin = str(origin_key or getattr(self, "_theme_picker_origin", None) or self.theme_id)
        tr = getattr(self, "theme_transition", None)
        try:
            if tr is not None:
                summary = tr.apply(key, persist=False, preview=True, origin_key=origin)
                if not summary.get("applied", False) and not summary.get("reason", "").startswith("instant"):
                    self._theme_preview_error = str(summary.get("error") or summary.get("reason") or "")
                else:
                    self._theme_preview_error = ""
                return summary
            old = self.theme_id
            self._apply_theme(key, persist=False)
            return {"animated": False, "reason": "preview:fallback", "old": old, "new": key,
                    "persist": False, "duration_ms": 0, "applied": True, "error": "", "preview": True, "origin": origin}
        except Exception as exc:
            self._theme_preview_error = type(exc).__name__ + ": " + str(exc)
            return {"animated": False, "reason": "failed:preview", "new": key, "applied": False,
                    "error": self._theme_preview_error}

    def _cancel_theme_preview(self, origin_key=None) -> dict:
        """ZH: 取消试色并反向揭示回打开选择器时的原主题；没有预览时不动画、不写设置。 EN: Cancel a preview and reverse-reveal the original theme from picker open; without a preview no animation or settings write occurs."""
        tr = getattr(self, "theme_transition", None)
        origin = str(origin_key or getattr(self, "_theme_picker_origin", None) or self.theme_id)
        try:
            if tr is not None and hasattr(tr, "is_preview_active") and tr.is_preview_active():
                return tr.cancel_preview(origin)
            if tr is not None and tr.is_animating():
                tr.finish()
            if self.theme_id != origin:
                self._apply_theme(origin, persist=False)
        except Exception as exc:
            try:
                self._apply_theme(origin, persist=False)
            except Exception:
                pass
            return {"animated": False, "reason": "failed:cancel", "new": origin, "applied": False,
                    "error": type(exc).__name__ + ": " + str(exc)}
        return {"animated": False, "reason": "cancel:none", "new": origin, "applied": True, "persist": False}

    def _commit_theme_choice(self, key: str) -> tuple:
        """ZH: 确认选择器展示的候选：若工作台尚未显示则先显示；设置只写一次；写入成功才结束试色会话并关闭选择器，失败保留可重试。 EN: Commit the candidate shown by the picker: display it first if needed, persist exactly once, and only finish the preview on success so failures stay retryable."""
        key = str(key or "")
        if not key or (key not in self.themes and key != "system"):
            return False, "unknown theme"
        tr = getattr(self, "theme_transition", None)
        try:
            if self.theme_id != key:
                summary = self._preview_theme_candidate(key, origin_key=getattr(self, "_theme_picker_origin", None) or self.theme_id)
                if not summary.get("applied", False):
                    return False, str(summary.get("error") or summary.get("reason") or "apply failed")
            ok, msg = self._write_theme_setting(key)
            if not ok:
                self._theme_save_error = msg
                return False, msg
            self._theme_save_error = ""
            if tr is not None and hasattr(tr, "is_preview_active") and tr.is_preview_active():
                tr.commit_preview(key)
            self.theme_id = key
            return True, ""
        except Exception as exc:
            msg = type(exc).__name__ + ": " + str(exc)
            self._theme_save_error = msg
            return False, msg

    def _apply_theme(self, key: str, persist: bool = True):
        tr = getattr(self, "theme_transition", None)
        try:
            if tr is not None and tr.is_animating():
                tr.finish()
        except Exception:
            pass
        if key not in self.themes and key != "system":
            key = "system"
        self.theme_id = key
        data = resolve(key, self.themes)
        c = data.get("colors", {})
        self.colors = c
        kind = str(data.get("kind", ""))
        qss_colors = dict(c)
        qss_colors["_kind"] = kind
        base_qss = theme_qss(qss_colors, font_scale=getattr(self, "font_scale", 100))
        menu_qss = (
            "QMenuBar{background:transparent;color:%(text)s;border:0;padding:0;spacing:0;}"
            "QMenuBar::item{background:transparent;color:%(text)s;padding:3px 7px;border-radius:4px;}"
            "QMenuBar::item:selected{background:%(selected)s;color:%(text)s;}"
            "QMenuBar::item:pressed{background:%(selected)s;}"
            "QMenuBar::item:disabled{color:%(weak)s;}"
            "QToolButton#qt_menubar_ext_button{background:%(panel)s;color:%(text)s;border:1px solid %(border)s;border-radius:4px;padding:0px;min-width:26px;min-height:26px;font-weight:600;}"
            "QToolButton#qt_menubar_ext_button:hover{background:%(selected)s;border:1px solid %(accent)s;}"
            "QToolButton#qt_menubar_ext_button:pressed{background:%(selected)s;border-color:%(accent)s;}"
            "QToolButton#qt_menubar_ext_button:focus{border:1px solid %(accent)s;}"
            "QSplitter#workspaceUpperSplit{background:transparent;}"
            "QSplitter#workspaceUpperSplit::handle{background:%(border)s;}"
            "QSplitter#workspaceUpperSplit::handle:hover{background:%(accent)s;}"
            "QMenu{background:%(panel)s;color:%(text)s;border:1px solid %(border)s;}"
            "QMenu::item:disabled{color:%(weak)s;}"
        ) % {"text": c.get("text", "#222222"), "selected": c.get("selected", "#E4F6D4"),
             "weak": c.get("weak", "#777777"), "panel": c.get("panel", "#FFFFFF"), "border": c.get("border", "#CFCFCF"),
             "accent": c.get("accent", "#0078D4")}
        self.setStyleSheet(base_qss + "\n" + menu_qss)
        self._refresh_font_scale_ui()
        for b in self.findChildren(QPushButton):
            ic = b.property("icon_name")
            if ic:
                on_acc = b.objectName() in ("mainAction", "primary", "danger")
                b.setIcon(icon(ic, c.get("onAccent", "#ffffff") if on_acc else c.get("text", "#222222")))
        for b in self.findChildren(QToolButton):
            ic = b.property("icon_name")
            if ic:
                on_acc = b.objectName() in ("mainAction", "primary", "danger")
                b.setIcon(icon(ic, c.get("onAccent", "#ffffff") if on_acc else c.get("text", "#222222")))
        try:
            # ZH: 页签用主题语义色派生配色；旧主题无专用键也可回退，且不动测量色标。
            # EN: Tabs derive colours from theme semantics with fallback for older themes and leave measurement colours untouched.
            self.workspace.set_theme(c, kind)
        except Exception:
            pass
        try:
            hc = kind.startswith("hc")
            for rb in list(self.rail_buttons) + [self.rail_extensions, self.rail_more, self.rail_settings]:
                if hasattr(rb, "apply_theme"):
                    rb.apply_theme(c, hc)
                    _ic = rb.property("icon_name")
                    if _ic:
                        rb.setIcon(icon(_ic, c.get("text", "#222222")))
                    rb.setIconSize(QSize(RAIL_ICON_SIZE, RAIL_ICON_SIZE))
        except Exception:
            pass
        try:
            self._retranslate_workspace_aux()
        except Exception:
            pass
        for w in (self.heat, self.tr_plot, self.tr_temp_plot, self.health_plot):
            try:
                w.set_theme(c)
            except Exception:
                pass
        try:
            if hasattr(self, "timeline"):
                self.timeline.apply_theme(c, kind)
        except Exception:
            pass
        try:
            if hasattr(self, "board_center_page"):
                self.board_center_page.apply_theme(c)
            if hasattr(self, "rate_editor"):
                self.rate_editor.apply_theme(c)
            if getattr(self, "_wiring_dialog", None) is not None:
                try:
                    self._wiring_dialog.panel.apply_theme(c, int(getattr(self, "font_scale", 100) or 100))
                except Exception:
                    pass
        except Exception:
            pass
        self.sb_theme.setText(_tr("msg.2c6616edbc70") + str(data.get("name_en", data.get("name", key)) if _i18n.current_language() == "en-US" else data.get("name", key)))
        if persist:
            ok, msg = self._write_theme_setting(key)
            self._theme_save_error = "" if ok else msg
        self._refresh_brand_art()
        self._report_brand_failures()
        self._tree_sig = None
        self.update()

    def _open_theme_picker(self):
        old = self.theme_id
        self._theme_picker_origin = old
        dlg = ThemePicker(self, self.theme_id)
        try:
            dlg.exec()
            requested_updates = bool(getattr(dlg, "update_requested", False))
            choice = getattr(dlg, "choice", None)
            window_committed = bool(getattr(dlg, "window_committed", False))
            cancel_started = bool(getattr(dlg, "preview_cancel_requested", False))
        finally:
            dlg.deleteLater()
            self._theme_picker_origin = None
        tr = getattr(self, "theme_transition", None)
        if choice and not window_committed:
            ok, msg = self._commit_theme_choice(str(choice))
            if not ok:
                self._log("ERROR", _tr("ui.theme.save_failed", _0=msg), "theme")
        elif not choice:
            preview_alive = bool(tr is not None and hasattr(tr, "is_preview_active") and tr.is_preview_active())
            if not cancel_started and preview_alive:
                self._cancel_theme_preview(old)
            elif not cancel_started and self.theme_id != old:
                self._apply_theme(old, persist=False)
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
            self._refresh_recent_records()
        except Exception:
            pass
        try:
            if hasattr(self, "sensor_library_panel"):
                self.sensor_library_panel.retranslate_ui()
        except Exception:
            pass
        try:
            if hasattr(self, "rate_editor"):
                self.rate_editor.retranslate()
        except Exception:
            pass
        try:
            if hasattr(self, "sensor_profile_panel"):
                self.sensor_profile_panel.retranslate_ui()
            if hasattr(self, "side_sensor_label"):
                self.side_sensor_label.setText(_tr("ui.profile.title"))
            if hasattr(self, "wiring_btn"):
                self.wiring_btn.setText(_tr("ui.wiring.menu"))
                self.wiring_btn.setToolTip(_tr("ui.wiring.menu.tip"))
                self.wiring_btn.setAccessibleName(_tr("ui.wiring.menu"))
            if hasattr(self, "wiring_gesture_btn"):
                self.wiring_gesture_btn.setText(_tr("ui.wiring.sidebar.gesture"))
                self.wiring_gesture_btn.setToolTip(_tr("ui.gesture.menu.tip"))
                self.wiring_gesture_btn.setAccessibleName(_tr("ui.gesture.menu"))
            if getattr(self, "_wiring_dialog", None) is not None:
                try:
                    self._wiring_dialog.retranslate_ui()
                except Exception:
                    pass
            if getattr(self, "_gesture_dialog", None) is not None:
                try:
                    self._gesture_dialog.setWindowTitle(_tr("ui.gesture.title"))
                except Exception:
                    pass
            self._wiring_status_sig = None
            self._sync_wiring_sidebar()
        except Exception:
            pass
        try:
            self._retranslate_extensions_static()
        except Exception:
            pass
        self.refresh()
        try:
            self._arrange_status_items()
        except Exception:
            pass
        try:
            self._arrange()
        except Exception:
            pass
        try:
            self._sync_rail_checks()
            self._sync_rail_hints()
        except Exception:
            pass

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
        if hasattr(self, "dir_combo") and self.dir_combo.count() >= 2:
            self.dir_combo.setItemText(0, _tr("ui.controls.dir.fwd_short"))
            self.dir_combo.setItemText(1, _tr("ui.controls.dir.rev_short"))
        self._refresh_extensions(True, force=True)

    def _switch_language_dialog(self) -> None:
        """ZH: 设置对话框里的语言入口。 EN: Language entry in the settings dialog."""
        dlg = LanguageDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def _save_workspace_state(self):
        "ZH: 保存打开项/活动项/固定项的无副作用界面状态，仅供显式恢复上次会话使用；启动不自动恢复。 EN: Persist open/active/pinned harmless UI state for explicit last-session restore only; startup never restores it automatically."
        try:
            self.settings.setValue("workspace/state", json.dumps(self._workspace_model.snapshot(), ensure_ascii=False))
            self.settings.sync()
        except Exception:
            pass

    def _restore_last_session_workspace(self):
        "ZH: 显式恢复上次会话的视图布局（仅界面状态，不自动启动采集、录制、回放或固件操作）。 EN: Explicitly restore the last session view layout (UI state only; never starts capture, recording, playback or firmware actions)."
        try:
            raw = self.settings.value("workspace/state", "")
            data = json.loads(str(raw)) if raw else None
        except Exception:
            data = None
        if not data or not self._workspace_model.restore_snapshot(data):
            return False
        model = self._workspace_model
        self.workspace.refresh()
        if model.active:
            self.workspace.activate(model.active)
            self._activate_page(VIEW_PAGE[model.active])
        else:
            self._show_empty_workspace()
        self._save_workspace_state()
        return True

    def _restore_default_layout(self):
        "ZH: 恢复默认布局：重置面板可见性与分隔条、解除固定，保留已打开视图与运行状态，不发任何设备命令。 EN: Reset layout: restore panel visibility and splitters, unpin views, keep open views and running state, and send no device commands."
        self._side_override = None
        self._log_override = None
        self._inspect_override = None
        self._side_last_width = 260
        self._unread_count = 0
        if hasattr(self, "log_unread"):
            self.log_unread.setText("")
        for vid in list(self._workspace_model.pinned):
            self._workspace_model.unpin(vid)
        self._workspace_model.clear_history()
        if hasattr(self, "hsplit"):
            self.hsplit.setSizes([260, max(320, self.width() - 280)])
        upper_h = max(220, self.height() - 240)
        if hasattr(self, "upper_split"):
            timeline_h = max(36, self.timeline.sizeHint().height())
            self.upper_split.setSizes([max(120, upper_h - timeline_h), timeline_h])
        if hasattr(self, "vsplit"):
            self.vsplit.setSizes([upper_h, 140, 0])
        if hasattr(self, "workspace"):
            self.workspace.refresh()
        self._arrange()
        self._sync_rail_checks()
        self._sync_rail_hints()
        self._save_workspace_state()
        self.refresh()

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

    def _rail_activate_page(self, page: int) -> bool:
        "ZH: 活动栏页面入口四格规则（按点击前实际活动页与实际显示状态）：展开时点当前页只收起且页面不变，点另一有效页切页并继续展开；收起时点当前页只展开且页面不变，点另一有效页切页并继续收起；空工作区首次点击打开目标并保持原状态；齿轮/更多只开菜单。 EN: Four-state rule for rail page entries using the actual active page and visibility at click time: expanded+current collapses only, expanded+other navigates and stays expanded; collapsed+current expands only, collapsed+other navigates and stays collapsed; the first click from an empty workspace opens the target and keeps the prior sidebar state; gear/More only open menus."
        if isinstance(page, bool) or not isinstance(page, int):
            return False
        if not (0 <= page < len(getattr(self, "_rail_page_buttons", []))):
            return False
        btn = self._rail_page_buttons[page]
        if not btn.isEnabled():
            return False
        current = self.page if isinstance(self.page, int) else -1
        side_visible = bool(self.side.isVisible())
        if current >= 0 and page == current:
            # ZH: 同页图标不重复激活页面/页签/最近访问，只切换侧栏可见性。 EN: Current-page icon never reactivates the page/tab/MRU; it only toggles sidebar visibility.
            self._side_override = not side_visible
            self._arrange()
            self._sync_rail_checks()
            self._sync_rail_hints()
            return True
        # ZH: 其他有效页或空工作区：只复用统一导航入口；不设置展开覆盖，点击前后的侧栏显示状态保持不变。 EN: Other valid page or empty workspace: navigate through the single entry only; never force an expand override, so the pre-click sidebar visibility is preserved.
        self._set_page(page)
        self._arrange()
        self._sync_rail_checks()
        self._sync_rail_hints()
        return True

    def _sync_rail_checks(self):
        "ZH: 以当前页面同步活动栏勾选，避免 checkable 按钮自行翻转留下错误选中态。 EN: Sync rail checks from the current page so a checkable button's own toggle never leaves a wrong checked state."
        for k, b in enumerate(getattr(self, "rail_buttons", [])):
            b.blockSignals(True); b.setChecked(k == self.page); b.blockSignals(False)
        if hasattr(self, "rail_extensions"):
            self.rail_extensions.blockSignals(True); self.rail_extensions.setChecked(self.page == PAGE_EXTENSIONS); self.rail_extensions.blockSignals(False)

    def _sync_rail_hints(self):
        "ZH: 当前页图标提示追加“再次点击收起/点击展开侧栏”，其他页保持基础提示；语言切换后也刷新。 EN: Current-page icon tooltip appends collapse/expand hints while other pages keep base tips; refreshed after language changes too."
        side_visible = bool(getattr(self, "side", None) is not None and self.side.isVisible())
        keys = list(getattr(self, "_rail_tip_keys", []))
        for k, b in enumerate(getattr(self, "rail_buttons", [])):
            base = _tr(keys[k]) if k < len(keys) else PAGE_TITLES[k]
            tip = base
            if self.page == k:
                tip = base + " · " + _tr("ui.rail.current_collapse" if side_visible else "ui.rail.current_expand")
            b.setToolTip(tip); b.setAccessibleName(tip)
        if hasattr(self, "rail_extensions"):
            base = _tr("ui.extensions.title")
            tip = base + (" · " + _tr("ui.rail.current_collapse" if side_visible else "ui.rail.current_expand") if self.page == PAGE_EXTENSIONS else "")
            self.rail_extensions.setToolTip(tip); self.rail_extensions.setAccessibleName(tip)
        if hasattr(self, "side_drawer_close"):
            self.side_drawer_close.setToolTip(_tr("ui.sidebar.close_drawer")); self.side_drawer_close.setAccessibleName(_tr("ui.sidebar.close_drawer"))

    def _close_side_drawer(self):
        "ZH: 关闭窄窗抽屉侧栏并保留当前页面；只关闭临时覆盖，宽屏时按原自适应策略恢复侧栏。 EN: Close the narrow drawer while keeping the current page; dismiss the temporary overlay only, and wide windows return to the adaptive sidebar policy."
        self._side_override = None
        self._arrange()
        self._sync_rail_checks()
        self._sync_rail_hints()

    def _arrange_sidebar(self, small: bool):
        "ZH: 侧栏显示/隐藏、宽度记忆与窄窗抽屉：手动展开后保持选择；宽度不足时用可关闭抽屉覆盖，不挤没数据区/停止控件。 EN: Sidebar visibility, width memory and narrow drawer: manual choice sticks; when horizontal space is short a closable drawer overlays the workspace instead of squeezing data/stop controls."
        show_side = bool(self._side_override if self._side_override is not None else not small)
        if self.side.isVisible() and self.side.parent() is self.hsplit and self.side.width() > 0:
            self._side_last_width = max(215, min(420, int(self.side.width())))
        drawer = bool(show_side and self.width() < 900)
        was_drawer = bool(getattr(self, "_side_drawer_active", False))
        prev_visible = bool(getattr(self, "_side_visible_last", False))
        if drawer:
            if not was_drawer:
                if self.hsplit.indexOf(self.side) >= 0:
                    self.side.setParent(self.split_host)
                self._side_drawer_active = True
            self.side.setVisible(True)
            host_w = max(200, int(self.split_host.width()))
            host_h = max(120, int(self.split_host.height()))
            w = min(340, max(215, int(self._side_last_width)), max(200, host_w - 32))
            self.side.setGeometry(0, 0, w, host_h)
            self.side.raise_()
            if hasattr(self, "side_drawer_close"):
                self.side_drawer_close.setVisible(True)
                self.side_drawer_close.setGeometry(max(4, w - 32), 6, 26, 26)
                self.side_drawer_close.raise_()
        else:
            if was_drawer:
                if hasattr(self, "side_drawer_close"):
                    self.side_drawer_close.setVisible(False)
                if self.hsplit.indexOf(self.side) < 0:
                    self.hsplit.insertWidget(0, self.side)
                self._side_drawer_active = False
                self.side.show()
            self.side.setVisible(bool(show_side))
            if hasattr(self, "side_drawer_close"):
                self.side_drawer_close.setVisible(False)
            if show_side and (not prev_visible or was_drawer or self.side.width() <= 0):
                total = int(self.hsplit.width())
                if total > 0:
                    w = max(215, min(360, int(self._side_last_width)))
                    if total > w + 120:
                        self.hsplit.setSizes([w, max(120, total - w)])
        self._side_visible_last = bool(show_side)
        self._sync_rail_hints()

    def _toggle_side(self):
        self._side_override = not self.side.isVisible()
        self._arrange()
        self._sync_rail_checks()
        self._sync_rail_hints()

    def _toggle_log(self):
        self._log_override = not self.logframe.isVisible()
        if self._log_override:
            self._unread_count = 0
            self.log_unread.setText("")
        self._arrange()

    def _arrange(self):
        if not hasattr(self, "side"):
            return
        if not hasattr(self, 'sb_items'):
            return
        # ZH: 按实际客户区选择完整/紧凑/抽屉布局；不覆盖用户拖动过的分隔条尺寸。
        # EN: Choose full/compact/drawer layout from the actual client area; never overwrite user-dragged splitter sizes.
        small = self.width() < 1050 or self.height() < 600
        self._arrange_sidebar(small)
        if hasattr(self, "top_version"):
            try:
                self.top_version.setVisible((not self.side.isVisible()) and self._current_board() is not None)
            except Exception:
                pass
        show_log = self._log_override if self._log_override is not None else self.height() >= 560
        self.logframe.setVisible(bool(show_log))
        if hasattr(self, "logbar"):
            self.logbar.setVisible(not bool(show_log))
        if show_log:
            self._unread_count = 0
            self.log_unread.setText("")
        if hasattr(self, "welcome_layout"):
            _wsmall = self.width() < 1050 or self.height() < 600
            self.welcome_layout.setContentsMargins(20 if _wsmall else 36, 12 if _wsmall else 24,
                                                    20 if _wsmall else 36, 10 if _wsmall else 20)
            self.welcome_layout.setSpacing(6 if _wsmall else 12)
            self.welcome_intro.setVisible(self.height() >= 560)
            self.welcome_recent.setMinimumHeight(64 if _wsmall else 150)
            self.welcome_recent.setMaximumHeight(104 if _wsmall else 320)
        self._arrange_status_items()
        self.rail.setVisible(self.width() >= 620)
        if hasattr(self, "side_restore_btn"):
            self.side_restore_btn.setVisible(not self.side.isVisible())
        self._style_workbench_corners()
        # ZH: 小屏或矮窗口默认收起检查器，摘要行“详情”可展开；保留手动选择。
        # EN: On small/short windows the inspector starts collapsed and Details can reopen it; an explicit user choice is preserved.
        if hasattr(self, "hm_inspect_scroll"):
            default_inspect = self.width() >= 1050 and self.height() >= 600
            show_inspect = self._inspect_override if self._inspect_override is not None else default_inspect
            self.hm_inspect_scroll.setVisible(bool(show_inspect))
            self.hm_inspect_toggle.blockSignals(True)
            self.hm_inspect_toggle.setChecked(bool(show_inspect))
            self.hm_inspect_toggle.blockSignals(False)
        self._arrange_rail()
        if hasattr(self, "rail") and self.rail.isVisible():
            QTimer.singleShot(0, self._arrange_rail)
        self._update_log_bar()
        self._arrange_heat_footer()
        self._refresh_stop_all_button()
        self._fit_top_bar(force=True)
        if self.page == -1:
            self._update_empty_workspace(self._current_board() if self.engine.boards else None)

    def _arrange_heat_footer(self):
        "ZH: 按热图控件实际可用高度重排底部信息：高度不足时把坏点数量放入独立页脚标签，并把次要矩阵说明移入详情与悬停提示；空间充足时保持色标下的坏点行和底部矩阵说明。 EN: Reflow the heatmap footer by the heat widget's actual available height: when height is short, put the bad-pixel count in a dedicated footer label and move the secondary matrix note into details and tooltips; when roomy, keep the bad-pixel line under the colour bar and the matrix note beside the controls."
        if not all(hasattr(self, x) for x in ("heat", "hm_bad", "hm_caption", "hm_matrix_note")):
            return
        h = int(self.heat.height())
        compact = bool(0 < h < HEAT_FOOTER_COMPACT_BELOW)
        self._heat_compact = compact
        has_codes = self.heat.codes is not None
        cap = self.hm_caption.text()
        bad_text = _tr("msg.b2a77fafd7ba", _0=self.heat.bad_count) if has_codes else ""
        if self.hm_bad.text() != bad_text:
            self.hm_bad.setText(bad_text)
            self.hm_bad.setAccessibleName(bad_text)
        self.hm_bad.setVisible(bool(compact and has_codes and bad_text))
        self.hm_caption.setVisible(not compact)
        note_text = cap if compact else ""
        if self.hm_matrix_note.text() != note_text:
            self.hm_matrix_note.setText(note_text)
        self.hm_matrix_note.setVisible(bool(compact and cap))
        # ZH: 紧凑模式把矩阵说明放入详情时，同时写入“详情”按钮的悬停提示，未展开详情也能发现该信息。
        # EN: When compact mode moves the matrix note into Details, include it in the Details button tooltip so the information is discoverable before expanding.
        details_tip = _tr("ui.heat.details_tip") + ((" — " + cap) if (compact and cap) else "")
        if self.hm_inspect_toggle.toolTip() != details_tip:
            self.hm_inspect_toggle.setToolTip(details_tip)
        self.heat.set_bad_in_footer(compact)

    def _set_top_search_mode(self, mode):
        "ZH: 按完整/短文本/纯图标三档设置搜索按钮，并保持完整命令面板提示；不改变快捷键行为。 EN: Set the search button in full/short/icon-only mode while keeping the full Command Palette tooltip; shortcut behaviour is unchanged."
        self._top_search_mode = mode
        sb = self.search_btn
        sb.setIcon(icon("search", self.colors.get("text", "#222222")))
        sb.setIconSize(QSize(16, 16))
        sb.setToolTip(_tr("msg.c566fd18de95"))
        sb.setAccessibleName(_tr("msg.c566fd18de95"))
        sb.setMinimumWidth(0)
        sb.setMaximumWidth(16777215)
        if mode == "icon":
            sb.setText("")
            sb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            width = max(34, sb.sizeHint().width())
            sb.setFixedWidth(width)
            return
        sb.setText(_tr("msg.f339b6438fd1") if mode == "full" else _tr("ui.search.short"))
        sb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        width = max(44, sb.sizeHint().width())
        sb.setMinimumWidth(min(420, width))
        sb.setMaximumWidth(420)

    def _real_guard_state(self):
        "ZH: 顶栏只在真实板采集/停止运行态显示保护按钮（当前板停止当前板、任一真实板显示停止全部）；仿真采集只走时间轴/菜单。 EN: The top bar shows protection only for real-board capture/stop states (Stop Current for the selected real board, Stop All when any real board is active); simulation capture stays in the timeline/menus."
        b = self._current_board() if self.engine.boards else None
        busy = ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed")
        cur_real = bool(b is not None and getattr(b, "source", "") != "sim" and getattr(b, "state", "") in busy)
        any_real = any(getattr(x, "source", "") != "sim" and getattr(x, "state", "") in busy for x in self.engine.boards.values())
        return cur_real, any_real

    def _menu_bar_min_width(self):
        "ZH: 顶栏菜单栏至少容纳文件、编辑与原生溢出入口，极窄时其余菜单进溢出；保证主菜单始终可达。 EN: The top menu bar always fits File, Edit and the native overflow entry; remaining menus move to overflow on narrow widths so the main menus stay reachable."
        try:
            fm = self.menu_bar.fontMetrics()
            total = 0
            for mid in ("file", "edit"):
                act = self.menu_bar_actions.get(mid)
                if act is None:
                    continue
                geo = self.menu_bar.actionGeometry(act)
                total += max(40, (geo.width() if geo.width() > 0 else 0), fm.horizontalAdvance(act.text()) + 24)
            return int(total + 16)
        except Exception:
            return 120
    def _top_fits(self):
        "ZH: 以布局完成后的真实矩形、控件所需宽度和互不相交判定顶栏是否放得下；QMenuBar 允许内部原生溢出，因此只要求其位于顶栏且不与他人重叠。 EN: Decide whether the top bar fits from completed rectangles, required widths and pairwise non-intersection; QMenuBar may overflow natively, so it only needs to stay inside the bar without overlapping others."
        try:
            self.top.layout().activate()
        except Exception:
            pass
        width, height = self.top.width(), self.top.height()
        if width <= 0 or height <= 0:
            return False
        visible = []
        for wd in (self.logo_btn, self.menu_bar, self.search_btn, self.badge, self.cur_label, self.top_version,
                   self.side_toggle_btn, self.output_toggle_btn, self.main_btn, self.stop_all_btn, self.top_more_btn):
            if wd is None or not wd.isVisible():
                continue
            g = wd.geometry()
            if g.left() < 0 or g.top() < 0 or g.right() >= width or g.bottom() >= height:
                return False
            if wd is not self.menu_bar:
                required = wd.sizeHint().width()
                if wd.maximumWidth() < required:
                    required = wd.maximumWidth()
                if wd.width() + 1 < required:
                    return False
            elif wd.width() < max(24, wd.minimumWidth()):
                return False
            visible.append((wd, g))
        for i in range(len(visible)):
            for j in range(i + 1, len(visible)):
                if visible[i][1].intersects(visible[j][1]):
                    return False
        return True

    def _prepare_menu_overflow(self):
        "ZH: 原生 QMenuBar 溢出按钮使用清晰省略号，具备可点击尺寸、主题样式、Tab 焦点与 Enter/Space 打开能力；菜单项仍由 Qt 原生溢出管理。 EN: The native QMenuBar overflow button uses a legible ellipsis with a clickable size, themed styling, Tab focus and Enter/Space opening; menu entries remain managed by Qt's native overflow."
        try:
            ext = self.menu_bar.findChild(QToolButton, "qt_menubar_ext_button")
        except Exception:
            ext = None
        if ext is None:
            return None
        if getattr(self, "_menu_ext_button", None) is not ext:
            self._menu_ext_button = ext
            ext.setAutoRaise(False)
            ext.setToolButtonStyle(Qt.ToolButtonTextOnly)
            ext.setText("…")
            ext.setFocusPolicy(Qt.StrongFocus)
            try:
                QWidget.setTabOrder(self.search_btn, ext)
                QWidget.setTabOrder(ext, self.side_toggle_btn)
            except Exception:
                pass
        tip = _tr("ui.top.more_tip")
        if ext.toolTip() != tip:
            ext.setToolTip(tip)
        if ext.accessibleName() != tip:
            ext.setAccessibleName(tip)
        return ext

    def _fit_top_bar(self, force=False):
        "ZH: 按可用宽度为顶栏分配控件：始终保留小品牌图标、可键盘进入的官方菜单栏、命令搜索、来源/目标与真实采集保护；先缩短搜索、收起窗口布局按钮到更多、再切纯图标搜索；仿真/记录/主题不再进入右上角。 EN: Allocate top-bar controls by width: always keep the compact brand, keyboard-accessible menu bar, command search, source/target and real-capture protection; first shorten search, move layout buttons into More, then use icon-only search; simulation/record/theme never enter the top-right."
        if not hasattr(self, "top_more_btn") or not hasattr(self, "top"):
            return
        self.menu_bar.setMinimumWidth(self._menu_bar_min_width())
        b = self._current_board() if self.engine.boards else None
        bg = getattr(self, "_main_bg_variants", None)
        main_sig = bg["full"] if bg else self.main_btn.text()
        cur_real, any_real = self._real_guard_state()
        sig = (self.width(), self.height(), _i18n.current_language(), self.side.isVisible(), self.theme_id,
               self.badge.text(), self.cur_label.text(), main_sig, self.main_btn.isEnabled(),
               self.top_version.text() if self.top_version.isVisible() else "", bool(self.top_version.isVisible()),
               self.stop_all_btn.text(), self.stop_all_btn.isEnabled(), cur_real, any_real, self.top.width())
        if bg:
            sig = sig + (bg["short"],)
        self._top_fit_sig = sig
        fw_visible = bool(b is not None and not self.side.isVisible())
        self.main_btn.setVisible(bool(cur_real))
        self.stop_all_btn.setVisible(bool(any_real))
        for wd in (self.logo_btn, self.menu_bar, self.search_btn, self.badge, self.cur_label,
                   self.side_toggle_btn, self.output_toggle_btn):
            wd.setVisible(True)
        self.top_version.setVisible(fw_visible)
        self.top_more_btn.setVisible(False)
        self.top_hidden = set()
        self._set_top_search_mode("full")
        if cur_real and self.width() < 700:
            # ZH: 极窄且真实板运行时把目标与停止按钮压到最短仍保留尾号和操作；完整信息留在工具提示/状态栏。
            # EN: On very narrow widths with a real board running, shorten target/stop while keeping the tail and action; full details stay in tooltips/status bar.
            tail = "#" + str(getattr(b, "uid_hex", ""))[-4:].upper()
            self.cur_label.setText(tail)
            self.cur_label.setToolTip(self.engine.board_display(b) + " · " + b.uid_hex)
            self.main_btn.setText(_tr("ui.capture.stop_current_short", _0=tail))
            self.main_btn.setAccessibleName(self.main_btn.toolTip() or self.main_btn.text())
        if bg:
            self._main_bg_mode = "full"
            self.main_btn.setText(bg["full"])
        def _hide_layout(key, wd):
            wd.setVisible(False)
            self.top_hidden.add(key)
            self.top_more_btn.setVisible(True)
        for kind, value in (("search", "short"), ("layout", "side"), ("layout", "output"), ("hide_top_version", ""), ("search", "icon")):
            if self._top_fits():
                break
            if kind == "search":
                self._set_top_search_mode(value)
            elif kind == "layout":
                _hide_layout(value, self.side_toggle_btn if value == "side" else self.output_toggle_btn)
            elif kind == "hide_top_version" and self.top_version.isVisible():
                self.top_version.setVisible(False)
                self.top_hidden.add("firmware")
                self.top_more_btn.setVisible(True)
        if bg:
            full_ok = self.main_btn.width() >= self.main_btn.sizeHint().width() and self._top_fits()
            if not full_ok:
                self._main_bg_mode = "short"
                self.main_btn.setText(bg["short"])
                try:
                    self.top.layout().activate()
                except Exception:
                    pass
        try:
            self.top.layout().activate()
        except Exception:
            pass
        self.menu_bar.updateGeometry()
        try:
            self._prepare_menu_overflow()
        except Exception:
            pass
        more_tip = _tr("ui.top.more") + " — " + _tr("ui.top.more_tip")
        self.top_more_btn.setToolTip(more_tip)
        self.top_more_btn.setAccessibleName(more_tip)

    def _build_top_more_menu(self):
        "ZH: 构建顶栏“更多”菜单，仅列出被收起的窗口布局/固件入口；不再迁移主题、记录、帮助或仿真按钮。 EN: Build the top-bar More menu listing only hidden window-layout/firmware entries; never migrate Theme, Record, Help or simulation buttons."
        menu = QMenu(self.top_more_btn)
        menu.setToolTipsVisible(True)
        ink = self.colors.get("text", "#222222")
        if "side" in self.top_hidden:
            act = menu.addAction(icon("panel", ink), _tr("ui.menu.view.toggle_side"))
            act.setCheckable(True); act.setChecked(bool(self.side.isVisible()))
            act.triggered.connect(lambda checked=False: self._toggle_side())
        if "output" in self.top_hidden:
            act = menu.addAction(icon("log", ink), _tr("ui.menu.view.toggle_output"))
            act.setCheckable(True); act.setChecked(bool(self.logframe.isVisible()))
            act.triggered.connect(lambda checked=False: self._toggle_log())
        if "firmware" in self.top_hidden:
            act = menu.addAction(icon("chip", ink), _tr("ui.menu.device.firmware"))
            act.triggered.connect(lambda checked=False: self._open_current_fw_center())
        if not menu.actions():
            none = menu.addAction(_tr("ui.top.more"))
            none.setEnabled(False)
        return menu
    def _show_top_more_menu(self):
        "ZH: 弹出顶栏更多菜单，执行被收起控件的同一动作。 EN: Pop up the top-bar More menu, invoking the same actions as the hidden controls."
        menu = self._build_top_more_menu()
        self._top_more_menu = menu
        menu.exec(self.top_more_btn.mapToGlobal(self.top_more_btn.rect().bottomLeft()))
        menu.deleteLater()

    def _arrange_status_items(self):
        "ZH: 按实际宽度与字体度量动态决定状态栏细节，优先保留更新、目标、来源、状态、录制与温度，空间不足时隐藏细节而不是截断核心文案。 EN: Fit status items using actual width and font metrics: keep update, target, source, state, recording and temperature first; hide secondary details instead of clipping core copy."
        if not hasattr(self, "sb_items"):
            return
        strip = getattr(self, "_update_task_strip", None)
        try:
            if strip is not None:
                strip.apply_density(self.width())
        except Exception:
            pass
        for nm in ("proto", "mode", "request", "recv", "draw", "gap"):
            if nm in self.sb_items:
                self.sb_items[nm].setVisible(False)
        self.sb_theme.setVisible(False)
        source = self.sb_items.get("source")
        if source is not None:
            source.setVisible(self.width() >= 700)
        self.sb_items["record"].setVisible(self.width() >= 760)
        active_update = getattr(self, "sb_update_task", None)
        update_entry = active_update if (self._update_task_active() and active_update is not None) else self.sb_update
        base = [update_entry, self.sb_items["board"], self.sb_state, self.sb_items["record"], self.sb_temp]
        if source is not None and source.isVisible():
            base.append(source)
        used = sum(max(0, w.sizeHint().width()) + 6 for w in base) + 10
        # ZH: 给运行状态/来源文案的长度变化预留余量，避免刷新时反复重排或挤压更新入口。
        # EN: Reserve room for changing state/source text so refreshes neither reflow repeatedly nor squeeze the update chip.
        remaining = int(self.width()) - used - 110
        if remaining <= 0:
            return
        for nm in ("recv", "draw", "gap", "mode", "rate", "request", "proto"):
            w = self.sb_items.get(nm)
            if w is None:
                continue
            need = max(0, w.sizeHint().width()) + 6
            if need <= remaining:
                w.setVisible(True)
                remaining -= need
        self.sb_theme.setVisible(False)

    def _style_workbench_corners(self):
        "ZH: 根据侧栏状态切换活动栏/设备树合并圆角，并在收起时由宿主留出 4px 窄缝。 EN: Toggle merged rail/sidebar corners from sidebar visibility and leave a 4px host gap when the sidebar is collapsed."
        if not hasattr(self, "rail") or not hasattr(self, "side") or not hasattr(self, "split_host_layout"):
            return
        merged = bool(self.side.isVisible() and self.rail.isVisible())
        for w in (self.rail, self.side):
            if bool(w.property("merged")) != merged:
                w.setProperty("merged", merged)
                try:
                    w.style().unpolish(w)
                    w.style().polish(w)
                except Exception:
                    pass
                w.update()
        gap = 4 if (self.rail.isVisible() and not self.side.isVisible()) else 0
        self.split_host_layout.setContentsMargins(gap, 0, 0, 0)

    def _run_deferred_rail_arrange(self):
        "ZH: 活动栏实际尺寸变化后重新计算溢出，避免在布局尚未完成时误判容量。 EN: Recompute overflow after the rail actually resizes so capacity is never judged before layout completes."
        self._rail_resize_pending = False
        self._arrange_rail()

    def _arrange_rail(self):
        "ZH: 按活动栏内容区实际高度与同一按钮尺寸计算容量，优先保留当前页和常用入口，其余收进更多菜单。 EN: Compute capacity from the rail content area and shared button size, keep the active view and frequent entries, and collect the rest in More."
        if not hasattr(self, "rail_more") or not hasattr(self, "_rail_page_buttons"):
            return
        if not self.rail.isVisible():
            return
        h = int(self.rail.height())
        if h < 80:
            if not getattr(self, "_rail_resize_pending", False):
                self._rail_resize_pending = True
                QTimer.singleShot(0, self._run_deferred_rail_arrange)
            return
        margins = self.rail_layout.contentsMargins()
        inner_h = max(0, h - margins.top() - margins.bottom() - 2)
        max_rows = max(2, (inner_h + RAIL_BUTTON_GAP) // RAIL_PITCH)
        all_pages = list(range(len(self._rail_page_buttons)))
        if len(all_pages) + 1 <= max_rows:
            visible_pages = set(all_pages)
            show_more = False
        else:
            cap_pages = max(1, max_rows - 2)
            visible = []
            for page in self._rail_priority:
                if len(visible) < cap_pages:
                    visible.append(page)
            active_page = self.page if 0 <= getattr(self, "page", -1) < len(self._rail_page_buttons) else None
            if active_page is not None and active_page not in visible:
                visible[-1] = active_page
            visible_pages = set(visible)
            show_more = True
        for page in all_pages:
            self._rail_page_buttons[page].setVisible(page in visible_pages)
        hidden = sorted(set(all_pages) - visible_pages)
        self._rail_hidden = hidden
        self.rail_more.setVisible(bool(show_more and hidden))
        active_hidden = bool(getattr(self, "page", -1) in hidden)
        self.rail_more.setProperty("attention", active_hidden)
        tip = (_tr("ui.rail.more_hidden", _0=len(hidden)) + " — " + _tr("ui.rail.overflow_hint")) if hidden else _tr("ui.rail.more")
        self.rail_more.setToolTip(tip)
        self.rail_more.setAccessibleName(tip)
        self.rail_more.update()
        # ZH: 真实布局后再核对最下面的可见项与底部设置是否相撞；若样式或字体令行高超出预算，继续收起最低优先级项。
        # EN: Verify the bottom visible row against Settings after real layout; if style/font makes rows exceed the budget, collect the lowest-priority entries too.
        for _ in range(4):
            self.rail_layout.activate()
            rows = []
            for i in range(self.rail_layout.count()):
                w = self.rail_layout.itemAt(i).widget()
                if w is not None and w is not self.rail_settings and w.isVisible():
                    rows.append(w)
            if not rows or rows[-1].geometry().bottom() < self.rail_settings.geometry().top():
                break
            removable = [p for p in reversed(self._rail_priority) if p in visible_pages and p != getattr(self, "page", -1)]
            if not removable:
                break
            drop = removable[0]
            visible_pages.discard(drop)
            self._rail_page_buttons[drop].setVisible(False)
            hidden = sorted(set(all_pages) - visible_pages)
            self._rail_hidden = hidden
            self.rail_more.setVisible(bool(hidden))
            if hidden:
                tip = _tr("ui.rail.more_hidden", _0=len(hidden)) + " — " + _tr("ui.rail.overflow_hint")
                self.rail_more.setToolTip(tip)
                self.rail_more.setAccessibleName(tip)
            self.rail_more.update()

    def _build_rail_more_menu(self):
        "ZH: 溢出菜单列出被收起的页面目标，并用可勾选项标出当前视图。 EN: Overflow menu lists hidden page targets and marks the current view with a checkable item."
        menu = QMenu(self.rail_more)
        menu.setToolTipsVisible(True)
        pages = list(getattr(self, "_rail_hidden", []))
        for page in pages:
            if 0 <= page < len(self._rail_page_buttons):
                title = PAGE_TITLES[page] if page < len(PAGE_TITLES) else WORKSPACE_TITLES[page]
                act = menu.addAction(icon(view_icon(VIEW_ORDER[page]), self.colors.get("text", "#222222")), title)
                act.setCheckable(True)
                act.setChecked(bool(getattr(self, "page", -1) == page))
                act.setToolTip(title)
                act.triggered.connect(lambda checked=False, p=page: self._rail_activate_page(p))
        return menu

    def _show_rail_more(self):
        "ZH: 点击活动栏更多按钮弹出溢出菜单。 EN: Clicking the rail More button pops up the overflow menu."
        menu = self._build_rail_more_menu()
        self._rail_more_menu = menu
        menu.exec(self.rail_more.mapToGlobal(self.rail_more.rect().bottomLeft()))
        menu.deleteLater()

    def _update_log_bar(self):
        "ZH: 折叠输出条显示未读数或已收起状态。 EN: The collapsed output bar shows the unread count or hidden state."
        if not hasattr(self, "logbar_label"):
            return
        if getattr(self, "_unread_count", 0) > 0:
            self.logbar_label.setText(_tr("ui.log.collapsed_label", _0=self._unread_count))
        else:
            self.logbar_label.setText(_tr("ui.log.no_unread"))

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
        # ZH: 统一导航入口：校验页码 → 打开/聚焦稳定视图 ID → 激活真实页面；信号不会递归。
        # EN: Unified navigation entry: validate page index → open/focus stable view ID → activate the real page; no signal recursion.
        if isinstance(i, bool) or not isinstance(i, int):
            return
        if not (0 <= i < len(VIEW_ORDER)):
            return
        self.workspace.activate(VIEW_ORDER[i])
        self._activate_page(i)
        try:
            self._save_workspace_state()
        except Exception:
            pass

    def _activate_page(self, i: int):
        "ZH: 内部激活已由导航入口打开的页面并刷新既有约定副作用，不新增页签或切板。 EN: Activate a page already opened by the navigation entry and run its existing side effects; never opens tabs or switches boards."
        self.page = i
        self.stack.setCurrentIndex(i)
        self.page_title.setText(PAGE_TITLES[i])
        self._bind_page_title(PAGE_TITLES[i])
        for k, b in enumerate(self.rail_buttons):
            b.setChecked(k == i)
        if hasattr(self, "rail_extensions"):
            self.rail_extensions.setChecked(i == PAGE_EXTENSIONS)
        try:
            if hasattr(self, "rail") and self.rail.isVisible():
                self._arrange_rail()
        except Exception:
            pass
        if not self._mru_cycling:
            self._mru_cycle = None
        if i == PAGE_HELP:
            self._load_help_index()
        if i == PAGE_FW:
            self._force_fw_refresh = True
        if i in (PAGE_REC, PAGE_WELCOME):
            self._refresh_recent_records()
        if i == PAGE_EXTENSIONS:
            try:
                self._restore_component_catalog_from_cache()
                self._refresh_extensions(True)
            except Exception:
                pass
        if i == PAGE_BOARDS:
            try:
                self.board_center_page.refresh_state()
            except Exception:
                pass
        self._sync_rail_hints()
        self.refresh()

    def _workspace_title(self, vid: str) -> str:
        "ZH: 页签标题按稳定视图 ID 取当前语言短名称。 EN: Tab titles resolve current-language short names by stable view ID."
        return WORKSPACE_TITLES[VIEW_PAGE[vid]]

    def _on_workspace_view_requested(self, vid: str):
        "ZH: 页签点击/菜单/键盘触发唯一导航入口 _set_page。 EN: Tab click/menu/keyboard requests go through the single navigation entry _set_page."
        if vid in VIEW_PAGE:
            self._set_page(VIEW_PAGE[vid])

    def _on_workspace_state_changed(self):
        "ZH: 关闭/固定/重排后的主窗口同步：按模型活动项切内容，空工作区显示可恢复页。 EN: Window sync after close/pin/reorder: show the model active page, or the recoverable empty workspace."
        model = self._workspace_model
        vid = model.active
        if vid is None:
            self._show_empty_workspace()
        elif self.page != VIEW_PAGE[vid]:
            self.workspace.activate(vid)
            self._activate_page(VIEW_PAGE[vid])
        else:
            self.workspace.refresh()
        self._save_workspace_state()

    def _show_empty_workspace(self):
        "ZH: 关闭最后一个视图后显示可恢复空工作区；顶栏目标与停止按钮保持可用。 EN: Show the recoverable empty workspace after the last view closes; the top-bar target and Stop remain usable."
        self.page = -1
        self.stack.setCurrentIndex(getattr(self, "empty_index", 0))
        empty_title = _tr("ui.workspace.empty_title")
        self.page_title.setText(empty_title)
        self._bind_page_title(empty_title)
        for b in self.rail_buttons:
            b.setChecked(False)
        if hasattr(self, "rail_extensions"):
            self.rail_extensions.setChecked(False)
        self._mru_cycle = None
        self._sync_rail_hints()
        self.refresh()

    def _update_empty_workspace(self, b=None):
        # ZH: 空工作区显示当前目标与可恢复状态；不重新打开视图、不发命令。 EN: Empty workspace shows the target and recovery availability without reopening views or sending commands.
        if not hasattr(self, "empty_target"):
            return
        if b is not None:
            self.empty_target.setText(_tr("ui.workspace.empty_target", _0=self.engine.board_display(b)))
        else:
            self.empty_target.setText(_tr("ui.workspace.empty_target", _0=_tr("msg.8c8350da7605")))
        can_restore = bool(self._workspace_model.closed)
        self.empty_restore_btn.setEnabled(can_restore)
        self.empty_restore_btn.setToolTip("" if can_restore else _tr("ui.workspace.no_closed"))

    def _retranslate_workspace_aux(self):
        # ZH: 语言/主题变化后刷新页签、空工作区菜单、活动栏溢出提示与折叠日志条。 EN: Refresh tabs, empty-workspace menu, rail overflow hints and collapsed output bar after language/theme changes.
        if hasattr(self, "workspace"):
            self.workspace.retranslate()
            self.workspace.refresh()
        if hasattr(self, "empty_open_btn"):
            self.empty_open_btn.setText(_tr("ui.workspace.open_view"))
            self.empty_open_btn.setAccessibleName(_tr("ui.workspace.open_view"))
            self.empty_open_btn.setToolTip(_tr("ui.workspace.empty_body"))
            old_menu = self.empty_open_btn.menu()
            self.empty_open_btn.setMenu(self._build_empty_open_menu())
            if old_menu is not None:
                old_menu.deleteLater()
        if hasattr(self, "rail_more"):
            self.rail_more.setToolTip(_tr("ui.rail.more"))
            self.rail_more.setAccessibleName(_tr("ui.rail.more"))
        if hasattr(self, "side_restore_btn"):
            self.side_restore_btn.setText(_tr("ui.sidebar.expand"))
            self.side_restore_btn.setToolTip(_tr("ui.sidebar.expand_tip"))
            self.side_restore_btn.setAccessibleName(_tr("ui.sidebar.expand"))
        if hasattr(self, "btn_experience"):
            self.btn_experience.setText(_tr("ui.board.welcome")); self.btn_experience.setToolTip(_tr("ui.board.welcome_tip"))
        if hasattr(self, "btn_add_sim"):
            self.btn_add_sim.setText(_tr("ui.board.sidebar_add")); self.btn_add_sim.setToolTip(_tr("ui.board.welcome_tip"))
        if hasattr(self, "welcome_add_sim"):
            self.welcome_add_sim.setText(_tr("ui.board.adv")); self.welcome_add_sim.setToolTip(_tr("ui.board.adv_menu.tip")); self.welcome_add_sim.setAccessibleName(_tr("ui.board.adv"))
        if hasattr(self, "health_board_btn"):
            self.health_board_btn.setText(_tr("ui.board.health.view")); self.health_board_btn.setToolTip(_tr("ui.board.context.view"))
        if hasattr(self, "board_center_page"):
            try:
                self.board_center_page.retranslate()
            except Exception:
                pass
        if hasattr(self, "rail_more"):
            self._arrange_rail()
        try:
            self._refresh_stop_all_button()
        except Exception:
            pass
        if hasattr(self, "logbar_label"):
            self._update_log_bar()
        if getattr(self, "page", -2) in (PAGE_REC, PAGE_WELCOME) and hasattr(self, "rec_list"):
            try:
                self._refresh_recent_records()
            except Exception:
                pass
        try:
            self._update_empty_workspace(self._current_board() if self.engine.boards else None)
        except Exception:
            pass
        try:
            WB.refresh_menu_bar(self)
        except Exception:
            pass
        try:
            if hasattr(self, "timeline"):
                self.timeline.retranslate()
        except Exception:
            pass
        for btn, tip in ((getattr(self, "side_toggle_btn", None), _tr("ui.menu.view.toggle_side") + " (Ctrl+B)"),
                         (getattr(self, "output_toggle_btn", None), _tr("ui.menu.view.toggle_output") + " (Ctrl+J)"),
                         (getattr(self, "logo_btn", None), _tr("msg.7b4e49131017")),
                         (getattr(self, "top_more_btn", None), _tr("ui.top.more_tip"))):
            if btn is not None:
                btn.setToolTip(tip)
                btn.setAccessibleName(tip)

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
            self._save_board_view_state(self.selected_key)
        self.selected_key = key
        self._controls_key = key
        # ZH: 切到尚无帧的目标时立即清空热图并显示其正确尺寸的空矩阵；不闪现上一块的帧或沿用越界选点。 EN: Switching to a board without frames clears the heatmap immediately and shows an empty grid of its dimensions; never flashes the previous frame or keeps an out-of-range selection.
        nb = self.engine.boards.get(key)
        if nb is not None and getattr(nb, "latest_codes", None) is None:
            self._heat_key = None
            self._qcounts = [0] * 5
            try:
                self.heat.set_data(None, 0, 0)
                self.heat.set_empty_grid(nb.rows, nb.cols, "")
            except Exception:
                pass
        self._load_capture_controls(key)
        self._restore_board_view_state(key)

    def _save_board_view_state(self, key):
        "ZH: 按设备内部稳定 key 保存热图选点、矩阵缩放与色标（对数/线性、锁定范围、上下限）；不涉及设备切换命令。 EN: Save heatmap selection, matrix zoom and colour scale (log/linear, range lock, bounds) per internal device key; no device commands are issued."
        if not key or not hasattr(self, "heat"):
            return
        self._board_view_state[key] = {
            "r": int(self.heat.sel_r), "c": int(self.heat.sel_c),
            "scale": str(self.heat.scale), "lock": bool(self.heat.lock_range),
            "lo": self.heat.lo, "hi": self.heat.hi, "zoom": float(self.heat.zoom),
        }

    def _restore_board_view_state(self, key):
        "ZH: 切板时恢复该设备上次的选点、缩放与色标；只更新视图控件，不修改采集对象。 EN: Restore the device view selection, zoom and colour scale on board switch; only view widgets change, never capture objects."
        if not hasattr(self, "heat"):
            return
        st = self._board_view_state.get(key) or {}
        scale = st.get("scale", "log")
        if scale not in ("log", "linear"):
            scale = "log"
        lock = bool(st.get("lock", False))
        heat = self.heat
        heat.set_scale(scale)
        heat.set_lock(lock)
        heat.set_zoom(float(st.get("zoom", 1.0)))
        heat.sel_r = int(st.get("r", 0))
        heat.sel_c = int(st.get("c", 0))
        b = self.engine.boards.get(key)
        rows = int(getattr(b, "rows", 0) or 0) if b is not None else 0
        cols = int(getattr(b, "cols", 0) or 0) if b is not None else 0
        if not rows or not cols:
            rows, cols = int(heat.rows or 0), int(heat.cols or 0)
        if rows and cols:
            heat.sel_r = min(max(0, heat.sel_r), rows - 1)
            heat.sel_c = min(max(0, heat.sel_c), cols - 1)
        else:
            heat.sel_r = 0; heat.sel_c = 0
        if lock and st.get("lo") is not None and st.get("hi") is not None:
            heat.lo, heat.hi = st.get("lo"), st.get("hi")
        idx = self.hm_scale.findData(scale)
        self.hm_scale.blockSignals(True)
        if idx >= 0:
            self.hm_scale.setCurrentIndex(idx)
        self.hm_scale.blockSignals(False)
        self.hm_lock.blockSignals(True)
        self.hm_lock.setChecked(lock)
        self.hm_lock.blockSignals(False)
        heat.update()

    def _open_rate_budget(self):
        "ZH: 09/08：从当前请求/确认帧率打开 CSV 导出估算入口（不启动采集/导出）。 EN: 09/08: open CSV export estimate entry seeded from the current requested/confirmed rate (starts nothing)."
        try:
            if hasattr(self, "_open_csv_export"):
                return self._open_csv_export(source="current")
        except Exception:
            pass
        self._log("INFO", _tr("ui.rate.label"), _tr("ui.csv.menu"))
        return None

    def _save_capture_controls(self, key):
        try:
            rate_mhz = self.rate_editor.current_mhz() or self.rate_editor.confirmed_mhz() or self.rate_editor.parsed_mhz() or 10000
        except Exception:
            rate_mhz = 10000
        self.capture_settings[key] = (self.mode_combo.currentData(), int(rate_mhz),
                                      self.single_check.isChecked(), self.dir_combo.currentData())

    def _rate_change_guard(self, key, board=None):
        "ZH: 录制/草稿/回放/退出锁期间禁止换速；不发送任何命令。 EN: Block rate changes while recording/drafts/replay/exit lock; sends no command."
        try:
            if self._exit_new_work_locked():
                return _tr("ui.rate.error.precondition")
        except Exception:
            pass
        if getattr(self, "recording", None) is not None or getattr(self, "demo", None) is not None:
            return _tr("ui.controls.rate.disabled.replay")
        b = board if board is not None else self.engine.boards.get(key)
        if getattr(b, "recorder", None) is not None or key in getattr(self, "_active_recording_drafts", {}):
            return _tr("ui.rate.error.recording")
        try:
            for d in self._pending_draft_infos():
                if str(getattr(d, "state", "")) in (RS.STATE_READY, RS.STATE_INTERRUPTED):
                    if str((getattr(d, "board", {}) or {}).get("key") or "") == str(key):
                        return _tr("ui.rate.error.recording")
        except Exception:
            pass
        return ""

    def _on_rate_confirmed(self, mhz):
        "ZH: 用户确认了整帧率输入：仅更新界面/日志，不发送命令；开始采集时按当前已验证值发送。 EN: User confirmed the rate text: updates UI/log only, sends no command; START uses the validated value."
        try:
            self._log("INFO", _tr("ui.rate.label"), RC.format_mhz(int(mhz)) + " Hz")
        except Exception:
            pass

    def _on_rate_change_requested(self, mhz):
        "ZH: 采集中“调整帧率…”：明确确认后停止本板旧会话并以新会话重新开始；取消不发 STOP。 EN: Adjust rate during capture: after explicit confirmation stop this board's old session and restart with a new one; cancel sends no STOP."
        b = self._current_board()
        if b is None or self.demo is not None or self.recording is not None:
            return
        guard = self._rate_change_guard(b.key, b)
        if guard:
            self._log("WARN", _tr("ui.rate.label"), guard)
            try:
                self.sb_state.setText(guard)
            except Exception:
                pass
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(_tr("ui.rate.confirm.title"))
        try:
            old_txt = RC.format_mhz(b.session.mhz_ack if b.session is not None else 0)
        except Exception:
            old_txt = "—"
        box.setText(_tr("ui.rate.confirm.body", old=old_txt, new=RC.format_mhz(int(mhz))))
        yes = box.addButton(_tr("ui.rate.confirm.ok"), QMessageBox.AcceptRole)
        box.addButton(_tr("ui.rate.confirm.cancel"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        ok, msg = self.engine.request_rate_change(b.key, int(mhz))
        if ok:
            ok2, msg2 = self.engine.confirm_rate_change(b.key)
            if not ok2 and msg2:
                self._log("WARN", _tr("ui.rate.label"), msg2)
        elif msg:
            self._log("WARN", _tr("ui.rate.label"), msg)
            try:
                self.rec_msg.setText(msg)
            except Exception:
                pass
        self.refresh()

    def _sync_rate_editor(self, b=None):
        "ZH: 将当前板/接口/模式/方向/门控会话同步到整帧率编辑器；不发送命令。 EN: Sync current board/interface/mode/direction/host gate/session to the rate editor without sending commands."
        if not hasattr(self, "rate_editor"):
            return
        b = b if b is not None else self._current_board()
        try:
            mode = int(self.mode_combo.currentData() or 2)
            direction = int(self.dir_combo.currentData() or 1)
            single = bool(self.single_check.isChecked())
            replay = self.demo is not None or self.recording is not None
            state = getattr(b, "state", "") if b is not None else ""
            exit_locked = bool(getattr(self, "_install_exit_in_progress", False) or self._exit_new_work_locked())
            recording = bool(b is not None and (getattr(b, "recorder", None) is not None
                                                or getattr(b, "key", None) in getattr(self, "_active_recording_drafts", {})))
            board_ready = bool(b is not None and getattr(b, "info", None) is not None
                               and getattr(b, "controllable", False)
                               and not getattr(b, "readonly_reason", "") and not getattr(b, "conflict", ""))
            enabled = bool(not replay and not exit_locked and not recording and board_ready
                           and state not in ("starting", "stopping", "stop_unconfirmed"))
            reason_key = ""
            params = {}
            if replay:
                reason_key = "ui.rate.disabled.replay"
            elif exit_locked:
                reason_key = "ui.rate.disabled.locked"
            elif recording:
                reason_key = "ui.rate.error.recording"
            elif state in ("starting", "stopping", "stop_unconfirmed"):
                reason_key = "ui.rate.disabled.stopping"
            elif b is None:
                reason_key = "ui.rate.disabled.no_board"
            elif getattr(b, "info", None) is None:
                reason_key = "ui.rate.disabled.no_handshake"
            elif getattr(b, "conflict", ""):
                reason_key = "ui.rate.disabled.conflict"
            elif getattr(b, "readonly_reason", ""):
                reason_key = "ui.rate.disabled.readonly"
                params = {"reason": str(getattr(b, "readonly_reason", ""))}
            elif not getattr(b, "controllable", False):
                reason_key = "ui.rate.disabled.not_controllable"
            self.rate_editor.sync_from_engine(self.engine, (b.key if b is not None else None), mode=mode, direction=direction, single=single, enabled=enabled, reason_key=reason_key, reason_params=params, capturing=None)
        except Exception:
            try:
                self.rate_editor._refresh_all()
            except Exception:
                pass

    def _rate_editor_start_value(self):
        "ZH: 开始前同步能力/当前值并返回 (ok, mHz, 错误文案)；单次模式返回 0 并保留连续值。 EN: Sync capability/current value before START and return (ok, mHz, error); single mode returns 0 while keeping the continuous value."
        b = self._current_board()
        if b is None or not hasattr(self, "rate_editor"):
            return False, None, _tr("ui.rate.error.no_active")
        self._sync_rate_editor(b)
        try:
            return self.rate_editor.start_value(single=bool(self.single_check.isChecked()))
        except Exception as exc:
            return False, None, type(exc).__name__ + ": " + str(exc)

    def _refresh_rate_options(self, b, *, preferred_mhz=None):
        "ZH: 09 兼容入口：刷新整帧率编辑器（不再使用固定档位表或 currentData 回退 500000）。 EN: 09 compatibility entry: refresh the rate editor (fixed preset table / currentData fallback to 500000 are gone)."
        self._sync_rate_editor(b)

    def _load_capture_controls(self, key):
        """ZH: 按目标板与有效控制口恢复/初始化参数；首次默认 P2、FWD、连续、10 Hz（受 INFO 限制），USB2 不继承 USB1 速率。 EN: Restore/initialise controls for the target board and effective control port; first use defaults to P2, FWD, continuous, 10 Hz within INFO limits, and USB2 never inherits a USB1 rate."""
        b = self.engine.boards.get(key)
        if b is None:
            return
        st = self.capture_settings.get(key)
        info = b.info
        if st is None:
            st = (2, 10000, False, 1)
        mode, mhz, single, direction = st
        if not self._direction_supported(b, direction):
            direction = 1
        di = self.dir_combo.findData(direction)
        self.dir_combo.blockSignals(True)
        self.dir_combo.setCurrentIndex(di if di >= 0 else 0)
        self.dir_combo.blockSignals(False)
        self._mode_sig = None
        self._refresh_mode_options(b)
        idx = self.mode_combo.findData(mode)
        if idx >= 0 and self.mode_combo.model().item(idx).isEnabled():
            self.mode_combo.setCurrentIndex(idx)
        self.single_check.setChecked(bool(single))
        self._refresh_rate_options(b)

    def _direction_supported(self, b, direction: int) -> bool:
        "ZH: 方向是否由当前 INFO 声明；L1 固定 FWD，双向 SIM 按标志位判断。 EN: Whether the direction is declared by current INFO; L1 is FWD-only and a bidirectional SIM uses its capability flags."
        if b is None or getattr(b, "info", None) is None:
            return int(direction) == 1
        info = b.info
        if getattr(info, "bidir", None) is None:
            return int(direction) == 1
        try:
            return bool(info.bidir.supports(int(direction)))
        except Exception:
            return int(direction) == 1

    def _rate_limit_mhz(self, b, mode=None, direction=None):
        "ZH: 按当前控制口、实际 INFO 的模式/方向上限取可用速率上限；缺少数据时返回 None（不臆造限制）。 EN: Allowed rate ceiling from the effective control port and actual INFO mode/direction limits; None when data is unavailable (no invented cap)."
        if b is None:
            return None
        try:
            port = self.engine._board_control_port(b)
        except Exception:
            port = None
        info = getattr(port, "info", None) if port is not None else None
        if info is None:
            info = b.info
        if info is None:
            return None
        md = int(mode if mode is not None else (self.mode_combo.currentData() or 2))
        dr = int(direction if direction is not None else (self.dir_combo.currentData() or 1))
        caps = []
        for v in (getattr(info, "max_acq", 0), getattr(info, "max_port", 0)):
            try:
                if int(v) > 0:
                    caps.append(int(v))
            except Exception:
                pass
        if getattr(info, "bidir", None) is not None:
            try:
                lim = info.bidir.limit(md, dr)
            except Exception:
                lim = None
            if not lim or int(lim) <= 0:
                return 0
            caps.append(int(lim))
        elif getattr(info, "mode_table", ()):
            lim = dict(info.mode_table).get(md, 0)
            if not lim or int(lim) <= 0:
                return 0
            caps.append(int(lim))
        return min(caps) if caps else None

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
        try:
            self._refresh_rate_options(b)
        except Exception:
            pass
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
        menu.addAction(_tr("ui.board.context.view"), lambda: self._open_board_center(BC.profile_for_kind(BC.kind_for_board(b))))
        menu.addAction(_tr("msg.f5bbdeb58d5c"), lambda: self._device_help(b))
        menu.addAction(_tr("msg.f4e08d9207ff"), lambda: self._fw_for_board(b))
        if b.ports:
            menu.addSeparator()
            if getattr(b, "source", "") == "sim":
                menu.addAction(_tr("ui.board.disconnect"), lambda k=key: self._boards_disconnect(k))
            else:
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
        if self._exit_new_work_locked():
            return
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
        """ZH: 进入板卡中心先选板；绝不自动添加任何模拟板。 EN: Open the board center to choose a board first; never adds simulators automatically."""
        self._open_board_center()

    def _open_board_center(self, profile_id=None):
        """ZH: 唯一的选板入口：只打开/复用板卡中心页签，不创建设备、不切换目标、不发 START、不退出回放。 EN: Single board chooser entry: opens/reuses the Boards tab without creating devices, changing the target, sending START or leaving playback."""
        if self._exit_new_work_locked():
            return False
        if isinstance(profile_id, str) and profile_id not in BC.BOARDS:
            profile_id = None
        self._boards_origin_page = self.page if self.page != PAGE_BOARDS else self._boards_origin_page
        try:
            self._set_page(PAGE_BOARDS)
        except Exception:
            return False
        try:
            self.board_center_page.select_profile(profile_id, show_detail=bool(profile_id))
        except Exception:
            pass
        return True

    def _view_current_board_intro(self):
        """ZH: 从健康页等入口查看当前（或默认）板卡介绍；不切换目标、不创建设备。 EN: Open the current (or default) board introduction from Health and similar entries without changing the target or creating devices."""
        b = self._current_board()
        kind = BC.kind_for_board(b)
        pid = BC.profile_for_kind(kind) if kind else None
        self._open_board_center(pid)

    def _boards_unique_uid(self) -> bytes:
        """ZH: 新模拟实例使用新的 12 字节 UID，绝不复用工厂固定 UID 制造多份同型号实例。 EN: Every new simulator instance gets a fresh 12-byte UID; factory-fixed UIDs are never reused to create multiple same-model instances."""
        used = {getattr(b, "uid_hex", "").upper() for b in self.engine.boards.values()}
        for _ in range(16):
            uid = uuid.uuid4().bytes[:12]
            if uid.hex().upper() not in used:
                return uid
        return uuid.uuid4().bytes[:12]

    def _boards_has_conflict(self) -> bool:
        "ZH: 当前正在回放/演示或任一板卡有活动采集时，新连接不得悄悄覆盖目标或退出回放。 EN: With playback/demo open or any board actively capturing, a new connection must not silently replace the target or leave playback."
        if self.demo is not None or self.recording is not None:
            return True
        for b in list(self.engine.boards.values()):
            if getattr(b, "state", "") in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"):
                return True
        return False

    def _boards_cleanup_pending(self, pending: dict) -> None:
        "ZH: 取消/失败时清理本次临时新增的板卡与端口（绝不触碰既有板卡）；停止轮询。 EN: Remove only the temporary board/ports created by this attempt on cancel/failure (never existing boards); stop polling."
        if not pending:
            return
        timer = pending.get("timer")
        if timer is not None:
            try:
                timer.stop(); timer.deleteLater()
            except Exception:
                pass
        before_boards = pending.get("before_boards") or set()
        before_ports = pending.get("before_ports") or set()
        uid_hex = str(pending.get("uid_hex") or "").upper()
        try:
            for key in list(self.engine.boards.keys()):
                if key not in before_boards and getattr(self.engine.boards.get(key), "uid_hex", "").upper() == uid_hex:
                    try:
                        self.engine.disconnect_board(key)
                    except Exception:
                        pass
            for pid in list(self.engine.ports.keys()):
                if pid in before_ports:
                    continue
                if len(pid) >= 2 and uid_hex and uid_hex[:8].lower() in str(pid).lower():
                    try:
                        self.engine.disconnect_port(pid)
                    except Exception:
                        pass
            try:
                sims = getattr(self.engine, "_sims", None)
                if sims is not None and uid_hex:
                    self.engine._sims = [vb for vb in sims if getattr(vb, "uid", b"").hex().upper() != uid_hex]
            except Exception:
                pass
        finally:
            self._boards_pending = None

    def _boards_cancel_connect(self):
        """ZH: 取消正在进行的模拟板握手并清理本次临时资源，不报错、不影响其他板。 EN: Cancel an in-flight simulator handshake, clean this attempt's temporary resources, and never disturb other boards."""
        pending = self._boards_pending
        if pending is None:
            return False
        self._boards_cleanup_pending(pending)
        try:
            self.board_center_page._last_error = ""
            self.board_center_page.set_connecting(False)
        except Exception:
            pass
        self.refresh()
        return True

    def _boards_end_pending(self, pending: dict) -> None:
        "ZH: 握手成功后只停止轮询并释放本次请求，保留新实例。 EN: On handshake success stop polling and release this request while keeping the new instance."
        if not pending:
            return
        timer = pending.get("timer")
        if timer is not None:
            try:
                timer.stop(); timer.deleteLater()
            except Exception:
                pass
        if self._boards_pending is pending:
            self._boards_pending = None

    def _boards_connect_from_center(self, kind: str, mode: str, *, force_new: bool = False) -> bool:
        """ZH: 从板卡中心显式创建一款模拟板：唯一 UID、等待真实 INFO 握手、失败/超时清理；已完成连接默认定位，另建实例才新增。 EN: Explicitly create one simulator from Boards: fresh UID, real INFO handshake wait, cleanup on failure/timeout; existing connections are located unless another instance is explicitly requested."""
        if self._exit_new_work_locked():
            return False
        if self._boards_pending is not None:
            return False
        pid = BC.profile_for_kind(kind)
        if not pid:
            return False
        if not force_new:
            existing = BC.matching_boards(self.engine, kind)
            if existing:
                self._boards_locate_from_center(kind, existing[0].key)
                return True
        conflict = self._boards_has_conflict()
        before_boards = set(self.engine.boards.keys())
        before_ports = set(self.engine.ports.keys())
        uid = self._boards_unique_uid()
        uid_hex = uid.hex().upper()
        try:
            if kind == "l1":
                roles = {"usb1": (1,), "usb2": (2,), "dual": (1, 2)}.get(str(mode), (1,))
                vb = simmod.make_l1(uid=uid, roles=roles)
            elif kind == "sim32":
                vb = simmod.make_bidir("32x32_interleaved", uid=uid)
            else:
                return False
            self.engine.add_simulator(vb)
        except Exception as exc:
            try:
                self.board_center_page.set_error(_tr("ui.board.error.generic", _0=str(exc)))
            except Exception:
                pass
            self._log("ERROR", _tr("ui.board.title"), str(exc))
            return False
        timer = QTimer(self)
        timer.setSingleShot(False)
        timer.setInterval(40)
        timer.timeout.connect(self._boards_poll_connect)
        pending = {"kind": kind, "mode": str(mode), "uid": uid, "uid_hex": uid_hex,
                   "before_boards": before_boards, "before_ports": before_ports, "conflict": conflict,
                   "started": time.monotonic(), "timer": timer}
        self._boards_pending = pending
        timer.start()
        try:
            self.board_center_page._last_error = ""
            self.board_center_page.set_connecting(True)
        except Exception:
            pass
        return True

    def _boards_poll_connect(self):
        "ZH: 轮询本次新增实例的真实 INFO 握手；成功后才选中或给出切换选择，超时清理临时资源。 EN: Poll the real INFO handshake for the new instance; only select or ask after success; clean temporary resources on timeout."
        pending = self._boards_pending
        if pending is None:
            return
        found = None
        for key, b in list(self.engine.boards.items()):
            if key in pending["before_boards"]:
                continue
            if getattr(b, "uid_hex", "").upper() == pending["uid_hex"] and getattr(b, "info", None) is not None:
                found = b
                break
        if found is None and time.monotonic() - pending["started"] > 6.0:
            self._boards_cleanup_pending(pending)
            try:
                self.board_center_page.set_error(_tr("ui.board.error.timeout"))
            except Exception:
                pass
            self.refresh()
            self._log("WARN", _tr("ui.board.title"), _tr("ui.board.error.timeout"))
            return
        if found is None:
            return
        self._boards_end_pending(pending)
        try:
            self.board_center_page.set_connecting(False)
        except Exception:
            pass
        self._boards_choice_key = None
        self.refresh()
        if pending.get("conflict"):
            self._boards_choice_key = found.key
            try:
                self.board_center_page.show_switch_choice(found.key)
            except Exception:
                pass
            self._log("INFO", _tr("ui.board.title"), _tr("ui.board.switch.prompt") + " " + self.engine.board_display(found))
            return
        self._boards_apply_target(found.key)

    def _boards_disconnect(self, key: str) -> bool:
        """ZH: 单独断开一块空闲模拟板并移除其临时记录；采集/录制/停止未确认中的板卡不得伪装已断开。 EN: Disconnect one idle simulator as a separate action and remove its temporary record; capturing/recording/stop-unconfirmed boards are never shown as disconnected."""
        b = self.engine.boards.get(key)
        if b is None or getattr(b, "source", "") != "sim":
            return False
        if getattr(b, "state", "") in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"):
            self._log("WARN", _tr("ui.board.disconnect"), _tr("ui.capture.stop_all_tip"))
            return False
        if getattr(b, "recorder", None) is not None:
            return False
        try:
            self.engine.disconnect_board(key)
        except Exception:
            return False
        if b.ports:
            return False
        try:
            self.engine.boards.pop(key, None)
            sims = getattr(self.engine, "_sims", None)
            if sims is not None:
                uh = getattr(b, "uid_hex", "").upper()
                self.engine._sims = [vb for vb in sims if getattr(vb, "uid", b"").hex().upper() != uh]
        except Exception:
            pass
        if self.selected_key == key:
            rest = [k for k in self.engine.boards.keys() if k != key]
            self.selected_key = rest[0] if rest else None
            self._controls_key = self.selected_key
            self._heat_key = None
            self._qcounts = [0] * 5
            try:
                self.heat.set_data(None, 0, 0)
            except Exception:
                pass
        self._tree_sig = None
        try:
            if self.board_center_page is not None:
                self.board_center_page.refresh_state()
        except Exception:
            pass
        self.refresh()
        return True

    def _boards_locate_from_center(self, kind: str, key: str) -> bool:
        """ZH: 定位已连接实例：默认操作，不新建 UID。若当前在回放或有活动板，先明确询问切换/保留。 EN: Locate an already connected instance (default action, no new UID); when playback or an active board exists, ask before switching."""
        if key not in self.engine.boards:
            return False
        if self._boards_has_conflict() and self.selected_key != key:
            self._boards_choice_key = key
            try:
                self.board_center_page.show_switch_choice(key)
            except Exception:
                pass
            return True
        self._boards_apply_target(key)
        return True

    def _boards_choose_switch(self, key: str, switch: bool) -> None:
        """ZH: 用户明确选择“切到新板”或“保留当前视图”；保留时不改目标、不退出回放。 EN: Explicit user choice of Switch or Keep; Keep changes neither target nor playback."""
        self._boards_choice_key = None
        if switch and key in self.engine.boards:
            self._boards_apply_target(key)
        else:
            try:
                self.board_center_page.refresh_state()
            except Exception:
                pass
            self.refresh()

    def _boards_apply_target(self, key: str):
        """ZH: 选中新连接/已连接的模拟板，清空上一板热图派生显示并进入热图等待“开始仿真”；不改变侧栏显示状态、不自动发 START。 EN: Select the newly or already connected simulator, clear the previous board's derived heat state and open Heat waiting for Start; never changes sidebar visibility and never sends START automatically."""
        b = self.engine.boards.get(key)
        if b is None:
            return False
        was_replay = self.demo is not None or self.recording is not None
        if was_replay:
            self._exit_replay()
        # ZH: 先清空上一块板的显示，再切目标与页面，避免闪现旧帧或继承越界选点。 EN: Clear the previous board display before switching target/page so no old frame or out-of-range selection briefly appears.
        self._heat_key = None
        self._qcounts = [0] * 5
        try:
            self.heat.set_data(None, 0, 0)
            self.heat.set_empty_grid(b.rows, b.cols, _tr("ui.board.waiting_start"))
        except Exception:
            pass
        if self.selected_key != key:
            self._select_board(key)
        else:
            self._controls_key = key
            self._load_capture_controls(key)
        # ZH: 多板切换只切目标与页面，不偷偷展开或收起侧栏；侧栏状态仅由用户显式操作/自适应断点决定。 EN: Board switching only changes target and page; it never expands or collapses the sidebar behind the user's back, leaving sidebar state to explicit actions and adaptive breakpoints.
        self._set_page(PAGE_HEAT)
        self.refresh()
        self._log("INFO", _tr("ui.board.title"), f"{self.engine.board_display(b)} · {_tr('ui.board.connected_idle')} · {_tr('ui.board.waiting_start')}")
        return True

    def open_demo_named(self, fn):
        path = resources.examples_dir() / fn
        try:
            d = demo_module.load_demo(path)
        except Exception as exc:
            self._log("ERROR", _tr("msg.b7518ad52fb7"), _tr("msg.74a10a8a4110", _0=fn, _1=exc))
            return
        self._load_demo(d)

    def _snapshot_live_view_for_media(self):
        "ZH: 进入演示/回放前记录原板与热图位置；仅在从实时上下文进入时保存，切演示/记录不覆盖。 EN: Save the original board and heat-map position before demo/replay; only when entering from live context, so switching demos/records never overwrites it."
        if self.demo is not None or self.recording is not None:
            return
        key = self.selected_key
        if key and key in self.engine.boards:
            self._save_board_view_state(key)
            self._media_saved_board = key
            self._media_saved_view = dict(self._board_view_state.get(key) or {})
        else:
            self._media_saved_board = None
            self._media_saved_view = None

    def _restore_live_view_after_media(self):
        "ZH: 退出演示/回放后恢复原板、选点、缩放和色标；后台采集/录制对象未被停止或重建。 EN: Restore the original board, selected point, zoom and colour scale after demo/replay; background captures/recordings are never stopped or rebuilt."
        key = self._media_saved_board; st = self._media_saved_view
        self._media_saved_board = None; self._media_saved_view = None
        self._heat_key = None
        self._view_pause_codes = None; self._view_pause_meta = None
        try:
            if hasattr(self, "timeline"):
                self.timeline.view_paused = False
        except Exception:
            pass
        if key and key in self.engine.boards:
            if key != self.selected_key:
                self.selected_key = key
                self._controls_key = key
                self._load_capture_controls(key)
            if st:
                self._board_view_state[key] = dict(st)
            self._restore_board_view_state(key)

    def _close_recording_handle(self):
        "ZH: 关闭旧记录视图持有的 frames.bin 句柄，避免切换/退出后文件仍被占用。 EN: Close the frames.bin handle held by the old recording view so files are not left locked after switching or exit."
        rec = getattr(self, "recording", None)
        if rec is not None and hasattr(rec, "close"):
            try:
                rec.close()
            except Exception:
                pass

    def _load_demo(self, d):
        self._snapshot_live_view_for_media()
        self._close_recording_handle()
        self.recording = None
        self.demo = d
        self.demo_session_i = 0
        self.replay_playing = False
        self.replay_t = 0.0; self.replay_index = 0
        self.heat.set_data(d.sessions[0].codes, d.rows, d.cols)
        self._set_page(PAGE_HEAT)
        self._log("INFO", _tr("msg.b7518ad52fb7"), _tr("msg.c0cd7cb4b941", _0=d.title, _1=d.rows, _2=d.cols, _3=len(d.sessions)))

    def _demo_set_session(self, index):
        "ZH: 切换到指定演示会话/方向（离线静态，不伪造成连续时间轴，不改后台采集）。 EN: Switch to the requested demo session/direction (offline static, never a fake continuous timeline, background capture untouched)."
        if self.demo is None or not self.demo.sessions:
            return False
        try:
            idx = int(index)
        except Exception:
            return False
        self.demo_session_i = max(0, min(len(self.demo.sessions) - 1, idx))
        s = self.demo.sessions[self.demo_session_i]
        self.heat.set_data(s.codes, self.demo.rows, self.demo.cols)
        self._heat_key = None
        self._log("INFO", _tr("msg.b7518ad52fb7"), _tr("msg.002e0558e1bc", _0=s.direction_name, _1=s.sid))
        self.refresh()
        return True

    def _demo_toggle_direction(self):
        if self.demo is None or len(self.demo.sessions) < 2:
            return
        return self._demo_set_session((self.demo_session_i + 1) % len(self.demo.sessions))

    def _exit_replay(self):
        had_media = self.demo is not None or self.recording is not None
        self.demo = None
        self._close_recording_handle()
        self.recording = None
        self.replay_playing = False
        try:
            self.rec_play_btn.setText(_tr("msg.21925350deba"))
            self.rec_slider.setEnabled(False)
            self.rec_play_btn.setEnabled(False)
        except Exception:
            pass
        if had_media:
            self._restore_live_view_after_media()
        try:
            self.timeline.refresh_state()
        except Exception:
            pass
        self.refresh()

    # ------------------------------------------------------------------ capture actions | ZH: ------------------------------------------------------------------ 捕捉动作
    def _stop_all_identity(self, board):
        "ZH: 记录停止目标的稳定设备键与采集会话/本次启动身份；同板重连或重新启动后身份必变。 EN: Record a stop target's stable device key plus capture-session or this-start identity; reconnect or restart on the same board always changes the identity."
        sess = getattr(board, "session", None)
        if sess is not None and bool(getattr(sess, "active", False)):
            return ("session", board.key, id(board), id(sess), int(getattr(sess, "sid", 0)),
                    float(getattr(sess, "started_at", 0.0)), int(getattr(sess, "owner_generation", 0)))
        return ("start", board.key, id(board), str(board.state),
                float(getattr(board, "state_changed_at", 0.0)), int(getattr(board, "boot", 0) or 0))

    def _stop_all_target_entry(self, kind, board):
        "ZH: 生成菜单与动作共用的目标条目快照（显示文案、状态、设备键和会话身份）。 EN: Build one target entry used by both menu and action (display copy, state, device key and session identity)."
        return {"key": board.key, "kind": kind, "token": self._stop_all_identity(board),
                "name": self.engine.board_display(board), "label": self._stop_all_target_label(board, kind),
                "state": board.state, "uid_hex": board.uid_hex}

    def _stop_all_snapshot(self, real_only=False):
        "ZH: 在菜单打开/动作触发前生成一份完整目标快照；可停止与只报告项分开，只有可停止项计入停止数量；real_only 仅用于顶栏真实板保护。 EN: Capture one complete target snapshot when the menu opens or before an action; actionable and report-only entries are separated and only actionable entries count; real_only is only for top-bar real-board protection."
        actionable = []
        report_only = []
        for kind, board in self._stop_all_targets(real_only=real_only):
            entry = self._stop_all_target_entry(kind, board)
            (actionable if kind == "stop" else report_only).append(entry)
        return {"actionable": actionable, "report_only": report_only, "real_only": bool(real_only)}

    @staticmethod
    def _stop_all_public(snapshot):
        "ZH: 把内部快照转成可记录/可 JSON 的清单，不暴露对象身份但也足以核对菜单与跳过项。 EN: Convert an internal snapshot to a log/JSON-safe list for comparing menu contents and skipped entries without exposing object identities."
        return [{k: e.get(k) for k in ("key", "kind", "name", "label", "state")}
                for group in ("actionable", "report_only") for e in (snapshot or {}).get(group, [])]

    @staticmethod
    def _stop_all_signature(snapshot):
        "ZH: 用设备键+类别+完整会话/启动身份构成比较签名，不使用数量、尾号或顺序判等。 EN: Compare snapshots by device key + kind + full session/start identity, never by count, UID suffix or order."
        return {(str(e.get("key")), str(e.get("kind")), e.get("token"))
                for group in ("actionable", "report_only") for e in (snapshot or {}).get(group, [])}

    def _stop_all_targets(self, real_only=False):
        "ZH: 返回采集状态板卡（保持旧接口）：采集/等待/启动中可发送停止，停止中/未确认只报告而不再发命令；real_only 过滤掉模拟板。 EN: Return capture-state boards (legacy interface): active/starting captures may receive STOP, while stopping/unconfirmed boards are reported without another command; real_only excludes simulated boards."
        rows = []
        for _key, board in list(self.engine.boards.items()):
            if real_only and getattr(board, "source", "") == "sim":
                continue
            if board.state in ("capturing", "waiting_first", "starting"):
                rows.append(("stop", board))
            elif board.state in ("stopping", "stop_unconfirmed"):
                rows.append(("unconfirmed", board))
        return rows

    def _stop_all_target_label(self, board, kind):
        "ZH: 目标菜单中列明设备名称、来源标识与当前状态。 EN: List each target's device name, source tag and current state in the menu."
        state = STATE_CN.get(board.state, board.state)
        return self.engine.board_display(board) + " · " + str(state)

    def _build_stop_all_menu(self, real_only=False):
        "ZH: 用同一份打开时快照构建菜单：可停止目标及数量、只报告的停止中/未确认项、一个带快照的批量动作；顶栏真实板保护只列真实板。 EN: Build the menu from one open-time snapshot: stoppable targets/count, report-only stopping/unconfirmed entries and one batch action bound to that snapshot; top-bar real protection lists real boards only."
        menu = QMenu(self.stop_all_btn)
        menu.setToolTipsVisible(True)
        snapshot = self._stop_all_snapshot(real_only=real_only)
        self._stop_all_menu_snapshot = snapshot
        actionable = snapshot["actionable"]
        report_only = snapshot["report_only"]
        title = menu.addAction(_tr("ui.capture.stop_all_menu_title", _0=len(actionable)))
        title.setEnabled(False)
        for entry in actionable:
            item = menu.addAction(entry["label"])
            item.setEnabled(False)
            item.setToolTip(entry["name"] + " · " + entry["uid_hex"])
        if not actionable and not report_only:
            none = menu.addAction(_tr("ui.capture.stop_all_none"))
            none.setEnabled(False)
        if report_only:
            menu.addSeparator()
            rtitle = menu.addAction(_tr("ui.capture.stop_all_report_only", _0=len(report_only)))
            rtitle.setEnabled(False)
            for entry in report_only:
                item = menu.addAction(entry["label"])
                item.setEnabled(False)
                item.setToolTip(entry["name"] + " · " + entry["uid_hex"])
        if actionable:
            menu.addSeparator()
            act = menu.addAction(_tr("ui.capture.stop_all_action", _0=len(actionable)))
            act.setIcon(icon("stop_all", self.colors.get("error", "#A52A1A")))
            act.triggered.connect(lambda checked=False, s=snapshot: self._stop_all_captures(s))
        return menu

    def _show_stop_all_menu(self, real_only=False):
        "ZH: 打开菜单时清掉旧提示并立即取目标快照；顶部真实板保护只停止真实板（real_only），设备菜单的停止全部可覆盖模拟板；动作只使用这份快照，执行前再核对。 EN: Clear any old notice and snapshot targets immediately when opening; top-bar real protection stops real boards only (real_only), while Device → Stop All may cover simulated boards; the action uses only this snapshot and re-validates before acting."
        if self._install_exit_in_progress:
            return
        if real_only:
            if not self.stop_all_btn.isEnabled():
                return
        else:
            ok, why = self._wb_stop_all_guard()
            if not ok:
                self._log("WARN", _tr("ui.capture.stop_all"), why)
                return
        self._stop_all_notice = ""
        menu = self._build_stop_all_menu(real_only=real_only)
        self._stop_all_menu = menu
        # ZH: 顶栏真实板保护从按钮下方展开；设备菜单入口（含模拟板）从鼠标位置展开，避免使用隐藏按钮坐标。
        # EN: Top-bar real protection opens below its button; the Device-menu entry (including simulated boards) opens at the cursor instead of a hidden button position.
        anchor = self.stop_all_btn.mapToGlobal(self.stop_all_btn.rect().bottomLeft()) if (real_only and self.stop_all_btn.isVisible()) else QCursor.pos()
        menu.exec(anchor)
        menu.deleteLater()

    def _refresh_stop_all_button(self):
        "ZH: 按可停止目标刷新停止全部的数量/启用态/提示与紧凑模式；停止中或未确认只报告，不计入“可停止 N 个”。 EN: Refresh Stop All count/enabled state/tooltip/compact mode from actionable targets; stopping/unconfirmed entries are report-only and never counted as stoppable targets."
        if not hasattr(self, "stop_all_btn"):
            return
        snapshot = self._stop_all_snapshot(real_only=True)
        actionable = snapshot["actionable"]
        report_only = snapshot["report_only"]
        n = len(actionable)
        label = _tr("ui.capture.stop_all")
        full = label + (" (%d)" % n if n else "")
        self.stop_all_btn.setText(full)
        self.stop_all_btn.setEnabled(bool(n) and not self._install_exit_in_progress)
        self.stop_all_btn.setToolButtonStyle(Qt.ToolButtonIconOnly if self.width() < 1120 else Qt.ToolButtonTextBesideIcon)
        sep = "、" if _i18n.current_language() == "zh-CN" else ", "
        names = sep.join(e["name"] for e in actionable)
        tip = _tr("ui.capture.stop_all_tip")
        if n:
            tip += " · " + str(n) + " · " + names
        if report_only:
            tip += " · " + _tr("ui.capture.stop_all_report_only", _0=len(report_only))
        notice = str(getattr(self, "_stop_all_notice", "") or "")
        if notice:
            tip = notice + " · " + tip
        self.stop_all_btn.setToolTip(tip)
        self.stop_all_btn.setAccessibleName((notice + " · " if notice else "") + full + " — " + _tr("ui.capture.stop_all_tip"))

    def _stop_all_captures(self, snapshot=None):
        "ZH: 仅对快照仍完全匹配的板卡/会话执行逐板停止并报告请求、失败、未确认；触发前目标集合或会话变化即取消并提示重新确认，不使用新目标补停。 EN: Stop only boards whose keys and sessions still exactly match the snapshot, reporting requested/failed/unconfirmed; any target/session change before triggering cancels the action with a re-confirm notice and never stops newly appeared targets."
        snapshot = self._stop_all_snapshot() if snapshot is None else snapshot
        current = self._stop_all_snapshot(real_only=bool(snapshot.get("real_only", False)))
        if self._stop_all_signature(snapshot) != self._stop_all_signature(current):
            self._stop_all_notice = _tr("ui.capture.stop_all_changed")
            self._last_stop_all_result = []
            self._last_stop_all_cancel = {
                "reason": "target_or_session_changed",
                "notice": self._stop_all_notice,
                "snapshot": self._stop_all_public(snapshot),
                "current": self._stop_all_public(current),
            }
            self._log("WARN", _tr("ui.capture.stop_all"), self._stop_all_notice)
            try:
                self.refresh()
            except Exception:
                pass
            return []
        self._stop_all_notice = ""
        self._last_stop_all_cancel = None
        results = []
        requested = failed = unconfirmed = 0
        for entry in snapshot["actionable"]:
            board = self.engine.boards.get(entry["key"])
            name = entry["name"]
            if board is None or self._stop_all_identity(board) != entry["token"]:
                failed += 1
                results.append({"key": entry["key"], "name": name, "kind": "stop", "outcome": "failed",
                                "ok": False, "message": _tr("ui.capture.stop_all_changed"),
                                "state_before": entry["state"], "state_after": "missing_or_changed"})
                continue
            before = board.state
            try:
                ok, message = self.engine.stop_capture(board.key)
            except Exception as exc:
                ok, message = False, str(exc)
            if ok:
                requested += 1
                outcome = "requested"
                detail = message or STATE_CN.get(board.state, board.state)
            else:
                failed += 1
                outcome = "failed"
                detail = message or STATE_CN.get(board.state, board.state)
            results.append({"key": board.key, "name": name, "kind": "stop", "outcome": outcome,
                            "ok": outcome == "requested", "message": detail,
                            "state_before": before, "state_after": board.state})
        for entry in snapshot["report_only"]:
            unconfirmed += 1
            detail = STATE_CN.get(entry["state"], entry["state"])
            results.append({"key": entry["key"], "name": entry["name"], "kind": "unconfirmed", "outcome": "unconfirmed",
                            "ok": False, "message": detail, "state_before": entry["state"], "state_after": entry["state"]})
        summary = _tr("ui.capture.stop_all_report", _0=requested, _1=failed, _2=unconfirmed)
        details = "; ".join(item["name"] + ": " + item["message"] for item in results if item["outcome"] != "requested")
        if results:
            level = "WARN" if (failed or unconfirmed) else "INFO"
            self._log(level, _tr("ui.capture.stop_all"), summary + (" — " + details if details else ""))
        else:
            self._log("INFO", _tr("ui.capture.stop_all"), _tr("ui.capture.stop_all_none"))
        self._last_stop_all_result = results
        try:
            self.refresh()
        except Exception:
            pass
        return results

    def _main_action(self):
        if self._exit_new_work_locked():
            return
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
        single = self.single_check.isChecked()
        direction = int(self.dir_combo.currentData() or 1)
        res = self._resolve_device(b)
        if not res or not res.get("ok"):
            self._log("WARN", _tr("ui.update.title"), _tr("ui.update.readonly", _0=self._component_reason_text(self._component_reason_code(res))))
            return
        rate_ok, mhz, rate_err = self._rate_editor_start_value()
        if not rate_ok:
            self._log("WARN", _tr("ui.rate.label"), rate_err or _tr("ui.rate.error.format"))
            try:
                self.sb_state.setText(rate_err or _tr("ui.rate.error.format"))
            except Exception:
                pass
            return
        self._save_capture_controls(b.key)
        try:
            self._geometry_for_b(b, prefer_applied=True)
        except Exception as exc:
            self._log("WARN", _tr("ui.wiring.title"), str(exc))
            try:
                self.sb_state.setText(str(exc))
            except Exception:
                pass
            return
        ok, msg = self.engine.start_capture(b.key, mode=mode, single=single, mhz=int(mhz or 0), direction=direction)
        if not ok:
            self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.fbe9f209d3f4") + msg)

    def _toggle_record(self):
        """ZH: 任务07：开始录制只创建私有草稿；结束录制只停止写入并生成待保存草稿（继续采集），由保存面板决定正式位置。 EN: Task 07: Start recording creates only a private draft; ending recording stops writing and produces a pending draft (capture continues), letting the save panel decide the formal location."""
        if self._exit_new_work_locked():
            return
        b = self._current_board()
        if b is None:
            return
        if b.recorder is not None or b.key in self._active_recording_drafts:
            if b.key not in self._active_recording_drafts:
                # ZH: 兼容经 engine.start_recording(directory=...) 直接启动的旧/测试流程：只结束该写入器，不伪造库草稿。 EN: Legacy/test flows that started via engine.start_recording(directory=...) directly only close that writer; no fake draft is invented.
                ok, path = self.engine.stop_recording(b.key)
                if ok:
                    self._log("INFO", _tr("msg.9058a1c2c59e"), _tr("msg.90d4441ba76d", _0=path))
                return
            self._finalize_active_recording(b.key, show_panel=True, reason=_tr("msg.c8bbdf43ddec"))
            return
        if b.session is None or not b.session.active:
            self._log("WARN", _tr("msg.9058a1c2c59e"), _tr("msg.9a50cde521bd"))
            return
        res = self._resolve_device(b)
        if not res or not res.get("ok"):
            self._log("WARN", _tr("msg.9058a1c2c59e"), _tr("ui.update.readonly", _0=self._component_reason_text(self._component_reason_code(res))))
            return
        if self.recording_store is None:
            self._log("ERROR", _tr("msg.9058a1c2c59e"), "recording store unavailable")
            return
        draft = None
        try:
            hint = RS.suggest_recording_name(b, b.session, rows=b.rows, cols=b.cols)
            draft = self.recording_store.begin_draft(board=b, session=b.session, name_hint=hint, rows=b.rows, cols=b.cols)
            ok, path = self.engine.start_recording(b.key, directory=draft.directory)
            if not ok:
                try:
                    self.recording_store.discard_draft(draft.draft_id, confirm=True)
                except Exception:
                    pass
                self._log("ERROR", _tr("msg.9058a1c2c59e"), str(path))
                return
            rw = b.recorder
            try:
                self.recording_store.bind_writer(draft.draft_id, rw)
            except Exception:
                pass
            self._active_recording_drafts[b.key] = {"draft_id": draft.draft_id, "writer": rw, "board_key": b.key}
            self._log("INFO", _tr("msg.9058a1c2c59e"), _tr("ui.rec.save.staging"))
            self.rec_msg.setText(_tr("ui.rec.save.staging"))
            self.refresh()
        except Exception as exc:
            if draft is not None:
                try:
                    self.recording_store.discard_draft(draft.draft_id, confirm=True)
                except Exception:
                    pass
            self._log("ERROR", _tr("msg.9058a1c2c59e"), type(exc).__name__ + ": " + str(exc))
            self.rec_msg.setText(type(exc).__name__ + ": " + str(exc))

    def _finalize_active_recording(self, key: str, *, show_panel: bool = True, reason: str = "", abnormal: bool = False, wait_close: bool = True):
        """ZH: 结束某板的写入并整理为待保存草稿；绝不在此时发布正式记录或加入最近列表。 EN: End one board's writing and organize a pending draft; never publishes a formal record or adds Recent here."""
        entry = self._active_recording_drafts.pop(key, None)
        if entry is None:
            return None
        b = self.engine.boards.get(key)
        rw = entry.get("writer") or (b.recorder if b is not None else None)
        draft_id = str(entry.get("draft_id") or "")
        if b is not None and getattr(b, "recorder", None) is not None:
            try:
                self.engine.stop_recording(key)
            except Exception:
                pass
        if rw is not None and not getattr(rw, "closed", False):
            try:
                rw.close(reason or _tr("msg.c8bbdf43ddec"))
            except Exception:
                pass
        store = self.recording_store
        if store is None or not draft_id:
            return None
        try:
            if abnormal:
                res = store.mark_interrupted(draft_id, writer=rw, reason=reason or "interrupted")
            else:
                res = store.finalize_draft(draft_id, writer=rw, reason=reason or _tr("msg.c8bbdf43ddec"))
        except Exception as exc:
            self._log("ERROR", _tr("msg.9058a1c2c59e"), "finalize draft: " + type(exc).__name__ + ": " + str(exc))
            return None
        state = str(getattr(res, "state", "") or "")
        try:
            if state == RS.STATE_EMPTY:
                self.rec_msg.setText(_tr("ui.rec.save.empty"))
                self._log("INFO", _tr("ui.rec.save.title"), _tr("ui.rec.save.empty"))
                try:
                    store.discard_draft(draft_id, confirm=True)
                except Exception:
                    pass
            elif state in (RS.STATE_READY, RS.STATE_INTERRUPTED):
                self.rec_msg.setText(_tr("ui.rec.save.title") + " · " + draft_id)
                self._log("INFO", _tr("ui.rec.save.title"), draft_id)
            else:
                self._log("WARN", _tr("ui.rec.save.title"), state + " · " + str(getattr(res, "message", "") or ""))
        except Exception:
            pass
        try:
            self._refresh_recent_records()
        except Exception:
            pass
        if show_panel and state in (RS.STATE_READY, RS.STATE_INTERRUPTED) and not getattr(self, "_closed", False) and not getattr(self, "_install_exit_in_progress", False):
            QTimer.singleShot(0, lambda d=draft_id: self._show_save_panel(d))
        return res

    def _poll_recording_drafts(self) -> None:
        """ZH: 轮询已结束/中断的活跃草稿并整理，等待用户决策；不在退出安装流程中弹保存面板。 EN: Poll active drafts whose writer ended or was interrupted and organize them for user decision; never opens a save panel during install exit."""
        if getattr(self, "_recording_pending_poll", False):
            return
        active = getattr(self, "_active_recording_drafts", None)
        if not active:
            return
        self._recording_pending_poll = True
        try:
            for key, entry in list(active.items()):
                b = self.engine.boards.get(key)
                rw = entry.get("writer")
                ended = bool(b is None or getattr(b, "recorder", None) is None or getattr(rw, "closed", False))
                if not ended:
                    continue
                abnormal = bool(b is None or getattr(b, "state", "") in ("disconnected", "lost") or getattr(rw, "error", None) or getattr(rw, "overflow", False))
                self._finalize_active_recording(key, show_panel=not getattr(self, "_install_exit_in_progress", False), reason=(getattr(b, "last_stop_reason", "") if b is not None else "lost") or "interrupted", abnormal=abnormal)
        finally:
            self._recording_pending_poll = False

    def _show_save_panel(self, draft_id: str):
        """ZH: 打开/复用“保存本次录制？”轻量非模态面板；不会同时弹出第二个模态框。 EN: Open/reuse the lightweight non-modal Save this recording panel; never shows a second modal dialog."""
        if self.recording_store is None or not draft_id:
            return None
        old = self._save_panels.get(draft_id)
        try:
            if old is not None and old.isVisible():
                old.raise_(); old.activateWindow(); return old
        except Exception:
            pass
        try:
            panel = SaveRecordingPanel(self, self.recording_store, draft_id)
            self._save_panels[draft_id] = panel
            panel.show()
            panel.raise_()
            return panel
        except Exception as exc:
            self._log("ERROR", _tr("ui.rec.save.title"), type(exc).__name__ + ": " + str(exc))
            return None

    def _on_recording_saved(self, draft_id: str, res, remember: bool = True) -> None:
        self._last_recording_save = res
        try:
            self.rec_msg.setText(_tr("ui.rec.save.saved", _0=res.target_path))
        except Exception:
            pass
        if getattr(res, "status", "") == "saved_index_pending" or getattr(res, "index_pending", False):
            self._log("WARN", _tr("ui.rec.save.title"), _tr("ui.rec.save.index_pending", _0=getattr(res, "index_error", "") or "?", _1=getattr(res, "target_path", "")))
        else:
            self._log("INFO", _tr("ui.rec.save.title"), _tr("ui.rec.save.saved", _0=getattr(res, "target_path", "")))
        try:
            settings = self.settings
            remember_on = str(settings.value("record/remember_parent", "0")).lower() in ("1", "true", "yes")
            if remember and remember_on and getattr(res, "target_path", ""):
                settings.setValue("record/save_parent", str(Path(res.target_path).parent))
                settings.sync()
        except Exception:
            pass
        self._refresh_recent_records()

    def _on_recording_discarded(self, draft_id: str, res) -> None:
        self._log("INFO", _tr("ui.rec.save.title"), _tr("ui.rec.save.discard_ok"))
        self.rec_msg.setText(_tr("ui.rec.save.discard_ok"))
        self._refresh_recent_records()

    def _on_recording_panel_closed(self, draft_id: str, outcome: str) -> None:
        panel = self._save_panels.pop(draft_id, None)
        if panel is not None:
            try:
                panel.deleteLater()
            except Exception:
                pass
        self._refresh_recent_records()

    def _heat_cell_changed(self, r, c):
        b = self._current_board()
        if b is not None and b.latest_codes is not None:
            try:
                geo = self._geometry_for_b(b, view=self._replay_view())
                b.selected_index = geo.board_flat_index(r + 1, c + 1) if geo is not None else r * b.cols + c
            except Exception:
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
            if self.logframe.isHidden():
                self._update_log_bar()
            return
        for ev in new:
            self._last_log_no = max(self._last_log_no, ev.no)
            self._append_log_text(ev)
        if self.logframe.isHidden():
            self._unread_count = getattr(self, "_unread_count", 0) + len(new)
            self.log_unread.setText(_tr("msg.7208582ee4b4", _0=self._unread_count))
        self._update_log_bar()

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
        try:
            if hasattr(self, "sensor_library_panel"):
                self.sensor_library_panel.binding_card.refresh()
        except Exception:
            pass

    def _import_calibration_path(self, path):
        b_cur = self._current_board()
        if self.recording is not None or self.demo is not None or (b_cur is not None and getattr(b_cur, "recorder", None) is not None):
            self.cal_msg.setText(_tr("ui.sensor_lib.lock_recording") if (b_cur is not None and getattr(b_cur, "recorder", None) is not None) else _tr("ui.sensor_lib.lock_replay"))
            self._log("WARN", _tr("msg.a2ae3ee8e5d2"), self.cal_msg.text())
            return False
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
        b_cur = self._current_board()
        if self.recording is not None or self.demo is not None or (b_cur is not None and getattr(b_cur, "recorder", None) is not None):
            self.cal_msg.setText(_tr("ui.sensor_lib.lock_recording") if (b_cur is not None and getattr(b_cur, "recorder", None) is not None) else _tr("ui.sensor_lib.lock_replay"))
            return
        if self.selected_key:
            self.engine.set_calibration(self.selected_key, None)
        self.curve = None
        self.cal_msg.setText("")
        self._refresh_calibration_view()
        self.refresh()

    def _cal_method_changed(self, *a):
        # Changing the method updates only the selected board's live binding. | ZH: 更改方法只会更新所选板的实时绑定。
        b_cur = self._current_board()
        if self.recording is not None or self.demo is not None or not self.selected_key:
            return
        if b_cur is not None and getattr(b_cur, "recorder", None) is not None:
            self.cal_msg.setText(_tr("ui.sensor_lib.lock_recording"))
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

    def _current_pressure(self, code, ohm, point=None):
        snap = self._active_calibration_snapshot()
        if not snap:
            return _tr("msg.c2a8705381df")
        if code is None:
            return _tr("msg.dd5f168e096e")
        if code > r16.MAX_CODE:
            return _tr("msg.baebe35dcbf8")
        # 12 临时调零：只对派生压力减偏移（逐点优先/全局兜底）；原始电阻、曲线、R₀ 不变，未启用时退回原曲线路径。
        # 12 temporary tare: subtract offset from derived pressure only (per-point first, global fallback); raw R/curve/R0 unchanged; fall back when inactive.
        try:
            import arrayreader.sensor_profiles as SP
            psnap = None
            replay = False
            if self.recording is not None:
                psnap = (self.recording.manifest or {}).get("sensor_profile")
                replay = True
            elif self.demo is None and self.selected_key:
                _bb = self.engine.boards.get(self.selected_key)
                psnap = getattr(_bb, "sensor_profile_snapshot", None) if _bb is not None else None
            if isinstance(psnap, dict) and psnap and psnap.get("curve"):
                tare = psnap.get("tare") if isinstance(psnap.get("tare"), dict) else {}
                if tare.get("active"):
                    v, _reason = SP.snapshot_pressure(psnap, float(ohm), point=point, apply_tare=True)
                    if v is not None:
                        cmeta = psnap.get("curve") or {}
                        prof = psnap.get("profile") or {}
                        if replay:
                            tag = _tr("msg.2f1b6529ec6b")
                        else:
                            tag = f"{prof.get('short_code') or cmeta.get('sensor_id', '?')} / {cmeta.get('version', '?')}"
                        return _tr("msg.4558a1c7e110", _0=v, _1=cmeta.get("unit_p", "kPa"), _2=tag)
        except Exception:
            pass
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
        if self._exit_new_work_locked():
            return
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
            self._poll_recording_drafts()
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
            elif self.page == PAGE_BOARDS:
                self.board_center_page.refresh_state()
            elif self.page == -1:
                self._update_empty_workspace(b)
            self._refresh_statusbar(b)
            try:
                self.timeline.refresh_state()
            except Exception:
                pass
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
            sig.append((b.key, b.info_serial, b.state, b.source, vd.text, len(b.ports), b.conflict,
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
            if getattr(b, "source", "") == "sim":
                # ZH: 设备树实例分组明确显示“模拟 · 已连接 · 状态”。 EN: Simulator instance group explicitly shows “Simulated · Connected · state”.
                st_txt = _tr("ui.board.state.idle") if b.state == "idle" else STATE_CN.get(b.state, b.state)
                line1 = f"{self.engine.board_display(b)} · {_tr('ui.board.source.sim')} · {_tr('ui.board.tree.connected')} · {st_txt}"
            else:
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
        # ZH: 先生成当前后台采集停止标签的长短候选；回放期间捕获变化时按实际测量宽度选择，其余状态清空候选项。
        # EN: Build long/short background-stop label candidates first; replay-with-capture picks by measured width, and other states clear the candidates.
        prev_bg_state = getattr(self, "_main_bg_state", None)
        prev_bg_mode = getattr(self, "_main_bg_mode", "full")
        self._main_bg_variants = None
        self._main_bg_state = None
        self._main_bg_mode = "full"
        # ZH: 紧凑宽度下来源徽标改用短名称，完整含义仍由状态栏/提示保留，避免文案被截断。
        # EN: At compact widths the source badge uses a short name while the status bar/tooltip keep the full meaning, so text is never clipped.
        compact = self.width() < 1200
        if self.demo is not None:
            long_badge, short_badge, style = _tr("msg.67f1db6e19f2"), _tr("msg.b7518ad52fb7"), "badgeWarn"
        elif self.recording is not None:
            long_badge, short_badge, style = _tr("msg.4f0637adba1f"), _tr("msg.747545e4a7a0"), "badgeWarn"
        elif b is not None:
            simulated = b.source == "sim"
            long_badge = _tr("msg.6437cfa33f3a") if simulated else _tr("msg.8669fc9247cd")
            short_badge = _tr("msg.b63d8b5e42b9") if simulated else _tr("msg.8669fc9247cd")
            style = "badgeWarn" if simulated else "badgeOk"
        else:
            long_badge = short_badge = _tr("msg.211357d22f4d")
            style = "badge"
        badge = short_badge if compact else long_badge
        self.badge.setText(badge)
        self.badge.setAccessibleName(long_badge)
        self._set_object(self.badge, style)
        if b is not None:
            # ZH: 宽屏显示完整目标；紧凑时保留目标词和可辨识尾号，完整信息在提示中。
            # EN: Wide layouts show the full target; compact layouts keep the target word and recognizable tail, with full details in the tooltip.
            tail = b.uid_hex[-4:].upper()
            if self.width() < 1200:
                self.cur_label.setText(_tr("ui.target.current") + " #" + tail)
            else:
                self.cur_label.setText(_tr("ui.target.current") + ": " + self.engine.board_display(b))
            self.cur_label.setToolTip(self.engine.board_display(b) + " · " + b.uid_hex)
        else:
            self.cur_label.setText(_tr("msg.8c8350da7605"))
            self.cur_label.setToolTip(self.cur_label.text())
        short = self._board_short(b) if b is not None else ""
        if b is not None and self.width() < 700:
            short = "#" + b.uid_hex[-4:].upper()
        active = b is not None and b.state in ("capturing", "waiting_first", "starting")
        busy = b is not None and b.state in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed")
        replay = self.demo is not None or self.recording is not None
        board_ready = (b is not None and b.info is not None and bool(getattr(b, "controllable", False))
                       and not b.readonly_reason and not b.conflict)
        try:
            self._sync_rate_editor(b)
        except Exception:
            pass
        try:
            self._sync_wiring_sidebar()
        except Exception:
            pass
        main_enabled = False
        if replay:
            if busy:
                # ZH: 回放期间的后台采集仍始终提供有目标的停止入口。 EN: A background capture during replay still always offers a target-labelled stop.
                full_bg = _tr("msg.a6754bde283e") + short + _tr("msg.b81b85b75d1e")
                short_bg = _tr("ui.capture.stop_bg_short", _0=short)
                bg_tip = _tr("ui.capture.stop_bg_tip", _0=self.engine.board_display(b))
                new_bg_state = (full_bg, short_bg, bg_tip)
                bg_mode = "short" if (prev_bg_state == new_bg_state and prev_bg_mode == "short") else "full"
                self._main_bg_variants = {"full": full_bg, "short": short_bg}
                self._main_bg_state = new_bg_state
                self._main_bg_mode = bg_mode
                self.main_btn.setText(short_bg if bg_mode == "short" else full_bg)
                self._set_object(self.main_btn, "danger")
                self._set_btn_icon(self.main_btn, "stop", True)
                main_enabled = True; mtip = bg_tip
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
                rate_state = self.rate_editor.state_snapshot() if hasattr(self, "rate_editor") else {}
                if hasattr(self, "rate_editor") and not self.rate_editor.can_start():
                    mtip = rate_state.get("error_text") or rate_state.get("state_text") or _tr("ui.rate.error.format")
                else:
                    main_enabled = True; mtip = _tr("msg.3d1d2d6aefc5")
        self.main_btn.setEnabled(bool(main_enabled and not self._install_exit_in_progress))
        self.main_btn.setToolTip(mtip)
        self.main_btn.setAccessibleName(mtip or self.main_btn.text())
        rec_on = b is not None and b.recorder is not None
        self.record_btn.setText(_tr("msg.9aa72a2a599b") if rec_on else _tr("msg.9058a1c2c59e"))
        record_enabled = (not replay) and (not self._install_exit_in_progress) and b is not None and (rec_on or (b.session is not None and b.session.active))
        # ZH: 仅在门控值变化时更新启用态，避免每个刷新周期无条件撤销控件的样式状态。
        # EN: Update enabled state only when the gating value changes so refreshes never invalidate the control style unconditionally.
        if getattr(self, "_record_enabled_state", None) != record_enabled:
            self.record_btn.setEnabled(record_enabled)
            self._record_enabled_state = record_enabled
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
        if getattr(self, "_dir_enabled_state", None) != dir_enabled:
            self.dir_combo.setEnabled(dir_enabled)
            self._dir_enabled_state = dir_enabled
        if dir_enabled:
            dtip = _tr("msg.9026edbc8654") if int(self.dir_combo.currentData() or 1) == 2 else _tr("msg.c92dadaea3a4")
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
        try:
            if hasattr(self, "capture_section_label"):
                if b is None:
                    ttl = _tr("msg.c67aa9f06d5c")
                else:
                    iface = ""
                    try:
                        iface = BC.connection_label(b) or ""
                    except Exception:
                        iface = ""
                    if not iface or iface == "—":
                        try:
                            port = self.engine._board_control_port(b)
                            iface = (getattr(port, "id", "") if port is not None else "") or "—"
                        except Exception:
                            iface = "—"
                    ttl = _tr("ui.rate.settings_title", _0=self.engine.board_display(b),
                              _1=_tr("ui.board.source.sim") if getattr(b, "source", "") == "sim" else _tr("ui.board.source.real"), _2=iface)
                if self.capture_section_label.text() != ttl:
                    self.capture_section_label.setText(ttl)
                    self.capture_section_label.setToolTip(ttl)
        except Exception:
            pass
        self.single_check.setEnabled(settings_enabled)
        self.mode_combo.setEnabled(settings_enabled)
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
        # 09：整帧率由 RateEditor 自己渲染原因/错误/上限；采集中仍可编辑待应用值（调整帧率…），因此不再按 busy 禁用。
        self._sync_rate_editor(b)
        for w in (self.single_check, self.mode_combo):
            w.setToolTip(stip)
            w.setAccessibleName(stip or w.currentText() if hasattr(w, "currentText") else stip or w.text())

        # Small-screen banner: current running version remains an entry even | ZH: 小屏横幅：当前运行版本仍为条目
        # when the device sidebar is collapsed. | ZH: 当设备侧边栏折叠时。
        if b is not None:
            vtxt = self._version_decision(b).text
            # ZH: 紧凑宽度下顶部版本标签只显示版本号，完整原因/更新源保留在工具提示；固件状态始终有短入口。
            # EN: At compact widths the top version label shows only the version number while the full reason/source stays in the tooltip; firmware status always keeps a short entry.
            if self.width() < 1200:
                first = vtxt.split(" · ")[0]
                toks = [tok for tok in first.replace("·", " ").split() if tok.startswith("v") and any(ch.isdigit() for ch in tok)]
                show_v = toks[-1] if toks else first
            elif self.width() < 1500:
                show_v = vtxt.split(" · ")[0]
            else:
                show_v = vtxt
            self.top_version.setText(show_v)
            self.top_version.setToolTip(vtxt + _tr("msg.2c62d69229fd"))
            self.top_version.setAccessibleName(vtxt)
        self.top_version.setVisible(b is not None and not self.side.isVisible())
        if self.page == -1:
            self._update_empty_workspace(b)
        self._refresh_stop_all_button()
        try:
            self._fit_top_bar()
        except Exception:
            pass

    def _refresh_statusbar(self, b):
        if self.demo is not None:
            fresh = self.demo.sessions[self.demo_session_i]
            self.sb_items["board"].setText(_tr("msg.b26852beccbd") + self.demo.name)
            self.sb_items["source"].setText(_tr("msg.67f1db6e19f2"))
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
            self.sb_items["source"].setText(_tr("msg.4f0637adba1f"))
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
            for k in ("source", "proto", "mode", "request", "rate", "recv", "gap", "record"):
                self.sb_items[k].setText("—")
            self.sb_state.setText(_tr("msg.ecc263c35c9c"))
        else:
            info = b.info
            self.sb_items["board"].setText(self.engine.board_display(b))
            self.sb_items["board"].setToolTip(self.engine.board_display(b) + " · " + b.uid_hex)
            self.sb_items["source"].setText(_tr("msg.6437cfa33f3a") if b.source == "sim" else _tr("msg.8669fc9247cd"))
            self.sb_items["proto"].setText(_tr("msg.007b35eb08ce", _0=info.minor if info else 0))
            s = b.session
            if s is not None and s.active:
                self.sb_items["mode"].setText(f"{P.MODE_NAMES.get(s.mode, '—')} · "
                                              f"{_tr("msg.6fe4ab9915ff") if s.single else RC.format_mhz(s.mhz_ack) + ' Hz'}")
                self.sb_items["request"].setText(_tr("msg.86a42d1ce900") + (_tr("msg.6fe4ab9915ff") if s.single else RC.format_mhz(s.mhz_req) + " Hz"))
                self.sb_items["rate"].setText(_tr("msg.1cef5845c140") + (_tr("msg.6fe4ab9915ff") if s.single else RC.format_mhz(s.mhz_ack) + " Hz"))
            else:
                # Follow the current selection for the idle hint (never hard-code P2). | ZH: 遵循空闲提示的当前选择（切勿硬编码 P2）。
                md = self.mode_combo.currentData()
                self.sb_items["mode"].setText((P.MODE_NAMES.get(md, str(md)) if md is not None
                                                else "—") + _tr("msg.b72f90a8e8a3"))
                req_mhz = 0
                try:
                    req_mhz = self.rate_editor.current_mhz() or self.rate_editor.confirmed_mhz() or self.rate_editor.parsed_mhz() or 0
                except Exception:
                    req_mhz = 0
                self.sb_items["request"].setText(_tr("msg.86a42d1ce900") + (_tr("msg.6fe4ab9915ff") if self.single_check.isChecked()
                                                         else (RC.format_mhz(int(req_mhz)) + " Hz" if req_mhz else "—")))
                self.sb_items["rate"].setText(_tr("msg.1d6913cbb1cc"))
            recv_text = _tr("msg.6072568db0b1", _0=len(b.rate_times))
            try:
                if s is not None and s.active and not s.single:
                    rstats = self.engine.rate_stats(b.key)
                    if rstats.get("low_rate"):
                        if rstats.get("waiting_next_frame"):
                            since_txt = RC.format_since(rstats.get("since_last_frame_s"))
                            recv_text = _tr("ui.rate.stats.waiting_next", _0=since_txt) + " · " + _tr("msg.6072568db0b1", _0=len(b.rate_times))
                        elif rstats.get("estimated_hz") is not None:
                            recv_text = _tr("ui.rate.stats.estimated", _0=f"{float(rstats.get('estimated_hz')):.3f}",
                                              _1=int(rstats.get("frame_intervals") or 0), _2=f"{float(rstats.get('spans_observed') or 0):.1f}") + " · " + _tr("msg.6072568db0b1", _0=len(b.rate_times))
            except Exception:
                pass
            self.sb_items["recv"].setText(recv_text)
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

    # ------------------------------------------------------------------ wiring geometry (tasks 10/13) | ZH: 接线/小阵列几何（任务10/13）
    def _geometry_for_b(self, b, *, view=None, prefer_applied=False):
        "ZH: 当前显示/导出几何：回放只认记录快照；实时优先当前/上次会话冻结的 wiring_active，空闲无帧时可用已应用映射；无映射即板端恒等。 EN: Display/export geometry: replay uses the recorded snapshot only; live prefers the session-frozen wiring_active and may use applied mapping when idle without frames; no mapping means board identity."
        if view is not None:
            if view.get("kind") == "record" and self.recording is not None:
                return AG.geometry_for_record(self.recording)
            return AG.identity_geometry(int(view.get("rows") or 0), int(view.get("cols") or 0))
        if b is None:
            return None
        info = getattr(b, "info", None)
        active = getattr(b, "wiring_active", None)
        applied_obj = getattr(b, "wiring_map_applied", None)
        applied = None
        try:
            applied = applied_obj.snapshot() if applied_obj is not None and hasattr(applied_obj, "snapshot") else None
        except Exception:
            applied = None
        mapping = active
        has_frame = getattr(b, "latest_codes", None) is not None
        sess_active = bool(getattr(getattr(b, "session", None), "active", False))
        if mapping is None and (prefer_applied or applied is not None and (not has_frame and not sess_active)):
            mapping = applied
        # ZH: 显示/导出所用几何的样片尺寸由“当前生效映射自身”决定；没有映射时只以活动档案尺寸作为期望值（尺寸不同则要求先配置映射）。
        # EN: The sensor size for display/export geometry follows the mapping actually in effect; without a mapping only the active profile size is expected (a different size requires mapping first).
        sensor_pair = None
        if isinstance(mapping, dict):
            mr, mc = mapping.get("sensor_rows"), mapping.get("sensor_cols")
            if mr and mc:
                try:
                    sensor_pair = (int(mr), int(mc))
                except Exception:
                    sensor_pair = None
        if sensor_pair is None:
            sensor_pair = self._profile_sensor_size_for_b(b)
        if mapping is None and sensor_pair is not None and info is not None and sensor_pair != (int(info.rows), int(info.cols)):
            return AG.geometry_for_sensor(info, sensor_pair[0], sensor_pair[1], None)
        return AG.geometry_for_board(info, mapping, expected_sensor=sensor_pair)

    def _record_geometry(self):
        try:
            return AG.geometry_for_record(self.recording) if self.recording is not None else None
        except Exception:
            return None

    def _current_geometry_error(self, b=None, view=None):
        try:
            self._geometry_for_b(b, view=view)
            return ""
        except Exception as exc:
            return str(exc)

    def _csv_export_mapping_for(self, key=""):
        "ZH: 提供当前板/当前帧的几何快照给 CSV 向导（不修改源）。 EN: Supply geometry snapshot of the current board/frame to the CSV wizard (read-only)."
        try:
            b = self.engine.boards.get(key) if key else self._current_board()
            geo = self._geometry_for_b(b)
            return geo.to_snapshot() if geo is not None else None
        except Exception:
            return None

    def csv_export_current_frame_error(self, key=""):
        "ZH: 当前帧 CSV 导出前的一致性核对（修复 P0）：末帧属于上一会话快照时，若当前样片/配置已变化（尺寸或同尺寸乱序映射）必须明确报错，禁止静默用错映射导出。 EN: Consistency check before current-frame CSV export (P0 repair): when the last frame belongs to a previous session snapshot and the configured profile/mapping has changed (size or same-size reordered mapping), return an explicit error instead of silently exporting with the wrong mapping."
        try:
            b = self.engine.boards.get(key) if key else self._current_board()
            if b is None or getattr(b, "info", None) is None or getattr(b, "latest_codes", None) is None:
                return ""
            from .mainwindow_wiring_host import _mapping_from_board
            from .. import array_geometry as AG
            info = b.info
            active = getattr(b, "wiring_active", None)
            active = copy.deepcopy(active) if isinstance(active, dict) and active else None
            ams = None
            if active is not None:
                ar, ac = active.get("sensor_rows"), active.get("sensor_cols")
                if ar and ac:
                    ams = (int(ar), int(ac))
            active_geo = AG.geometry_for_board(info, active, expected_sensor=ams)
            profile = getattr(b, "sensor_profile_snapshot", None)
            profile = profile if isinstance(profile, dict) and profile else None
            profile_size = self._profile_sensor_size_for_b(b) if profile is not None else None
            obj = _mapping_from_board(b)
            cfg_map = obj.snapshot() if obj is not None and hasattr(obj, "snapshot") else (obj if isinstance(obj, dict) else None)
            if profile is not None and profile_size is not None:
                if cfg_map is not None:
                    cms = (cfg_map.get("sensor_rows"), cfg_map.get("sensor_cols"))
                    cfg_geo = AG.geometry_for_board(info, cfg_map, expected_sensor=(profile_size or cms))
                else:
                    cfg_geo = AG.geometry_for_board(info, None, expected_sensor=profile_size)
            else:
                cms = None
                if isinstance(cfg_map, dict):
                    cr, cc = cfg_map.get("sensor_rows"), cfg_map.get("sensor_cols")
                    if cr and cc:
                        cms = (int(cr), int(cc))
                cfg_geo = AG.geometry_for_board(info, cfg_map, expected_sensor=cms)
            if getattr(active_geo, "fingerprint", None) != getattr(cfg_geo, "fingerprint", None):
                a_desc = f"{active_geo.sensor_rows}×{active_geo.sensor_cols} ({getattr(active_geo, 'fingerprint', '')[:18]})"
                c_desc = f"{cfg_geo.sensor_rows}×{cfg_geo.sensor_cols} ({getattr(cfg_geo, 'fingerprint', '')[:18]})"
                return _tr("ui.wiring.error.export_stale_frame", _0=a_desc, _1=c_desc)
            return ""
        except Exception as exc:
            return _tr("ui.wiring.error.export_conflict", _0=str(exc))

    def _refresh_heat(self, b):
        # ZH: 模拟板状态行、可见开始入口、等待占位与停止末帧标注只读真实状态；不发 START、不显示假帧率。 EN: Simulator status line, visible Start entry, waiting placeholder and stopped-last-frame label read real state only; never send START or show a fake frame rate.
        sim = b is not None and getattr(b, "source", "") == "sim"
        replay_now = self.demo is not None or self.recording is not None
        try:
            ready = bool(sim and b.info is not None and getattr(b, "controllable", False) and not b.readonly_reason and not b.conflict)
            self.hm_sim_start_btn.setVisible(bool(sim and not replay_now and getattr(b, "state", "") == "idle"))
            self.hm_sim_start_btn.setEnabled(bool(sim and ready and getattr(b, "state", "") == "idle" and not self._install_exit_in_progress and not self._exit_new_work_locked()))
            if sim and getattr(b, "state", "") != "idle":
                self.hm_sim_start_btn.setToolTip(_tr("ui.controls.settings.disabled.capturing") if b.state in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed") else _tr("ui.board.start_tip"))
            else:
                self.hm_sim_start_btn.setToolTip(_tr("ui.board.start_tip") if ready else _tr("ui.controls.start.disabled.await_info"))
            info_text = self._heat_sim_info_text(b, self._replay_view())
            bg_sims = [x for x in list(self.engine.boards.values()) if getattr(x, "source", "") == "sim" and getattr(x, "state", "") in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed")]
            self.hm_bg_stop_btn.setVisible(bool(bg_sims and not replay_now))
            self.hm_bg_stop_btn.setEnabled(bool(bg_sims and not self._install_exit_in_progress))
            if bg_sims:
                self.hm_bg_stop_btn.setText(_tr("ui.capture.stop_all_sim", _0=len(bg_sims)))
                self.hm_bg_stop_btn.setToolTip(_tr("ui.capture.stop_all_tip"))
                self.hm_bg_stop_btn.setAccessibleName(_tr("ui.capture.stop_all_sim", _0=len(bg_sims)))
        except Exception:
            info_text = ""
        try:
            self.hm_sim_info.setText(info_text)
            self.hm_sim_info.setToolTip(info_text)
            self.hm_sim_info.setAccessibleName(info_text)
            self.hm_sim_info.setVisible(bool(info_text))
        except Exception:
            pass
        view = self._replay_view()
        geo = None
        geo_err = ""
        try:
            geo = self._geometry_for_b(b, view=view)
        except Exception as exc:
            geo_err = str(exc)
        if view is not None:
            codes, rows, cols = view["codes"], view["rows"], view["cols"]
            if geo is not None:
                try:
                    codes = geo.to_sensor(codes)
                    rows, cols = geo.sensor_rows, geo.sensor_cols
                except Exception as exc:
                    geo_err = str(exc)
                    codes, rows, cols = None, 0, 0
            elif geo_err:
                codes, rows, cols = None, 0, 0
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
            dkey = (("demo", self.demo.name, self.demo_session_i) if view["kind"] == "demo" else \
                   ("record", id(self.recording), self.replay_index)) + (getattr(geo, "fingerprint", None),)
            if codes is None:
                self._heat_key = None
                self.heat.set_data(None, 0, 0)
                self._qcounts = [0] * 5
            elif getattr(self, "_heat_key", None) != dkey:
                self._heat_key = dkey
                self.heat.set_data(codes, rows, cols)
                qc = r16.quality_codes(np.asarray(codes, dtype=np.uint16).ravel())
                self._qcounts = np.bincount(qc, minlength=5).tolist()
        else:
            self.hm_mode_label.setVisible(False)
            self.hm_dir_btn.setVisible(False)
            self.hm_exit_btn.setVisible(False)
            # ZH: 暂停查看只冻结热图/时间显示，后台采集与录制继续；不实现回拖缓存，时间轴不可回拖。
            # EN: Pause View freezes only the displayed heat map/time while background capture and recording continue; no review cache, so the timeline is not seekable.
            paused_view = bool(getattr(getattr(self, "timeline", None), "view_paused", False))
            if paused_view and b is not None and b.latest_codes is not None and b.rows > 0:
                meta = getattr(self, "_view_pause_meta", None)
                if getattr(self, "_view_pause_codes", None) is None or not isinstance(meta, dict) or meta.get("key") != b.key:
                    self._view_pause_codes = np.array(b.latest_codes, copy=True)
                    self._view_pause_meta = {"key": b.key, "seq": b.latest_seq, "us": b.latest_us, "host": b.latest_host}
            elif not paused_view:
                self._view_pause_codes = None; self._view_pause_meta = None
            live_codes = b.latest_codes if b is not None else None
            live_seq = b.latest_seq if b is not None else None
            if paused_view and b is not None and getattr(self, "_view_pause_codes", None) is not None:
                live_codes = self._view_pause_codes
                live_seq = (self._view_pause_meta or {}).get("seq")
            if b is not None and live_codes is not None and b.rows > 0 and geo is not None:
                try:
                    logical_codes = geo.to_sensor(live_codes)
                    lrows, lcols = geo.sensor_rows, geo.sensor_cols
                    dkey = ("live", b.key, "paused" if paused_view else "live", live_seq, id(live_codes), geo.fingerprint)
                    if getattr(self, "_heat_key", None) != dkey:
                        self._heat_key = dkey
                        self.heat.set_data(logical_codes, lrows, lcols)
                        qc = r16.quality_codes(np.asarray(logical_codes, dtype=np.uint16).ravel())
                        self._qcounts = np.bincount(qc, minlength=5).tolist()
                except Exception as exc:
                    geo_err = str(exc)
                    self._heat_key = None
                    self.heat.set_data(None, 0, 0)
                    self._qcounts = [0] * 5
            elif getattr(self, "_heat_key", None) is not None:
                self._heat_key = None
                self.heat.set_data(None, 0, 0)
                self._qcounts = [0] * 5
            self.hm_caption.setText("")
            self.hm_caption.setToolTip("")
        rows, cols = self.heat.rows, self.heat.cols
        codes = self.heat.codes
        if codes is not None:
            try:
                self.heat.set_empty_grid(0, 0)
            except Exception:
                pass
        if self.heat.codes is None:
            try:
                if sim and b.rows > 0 and b.cols > 0 and getattr(b, "state", "") in ("idle", "starting", "waiting_first"):
                    waiting = _tr("ui.board.waiting_start") if b.state == "idle" else _tr("ui.board.waiting_first_frame")
                    if geo_err:
                        try:
                            waiting = _tr("ui.wiring.error.show_failed", _0=geo_err)
                        except Exception:
                            waiting = geo_err
                    er, ec = (geo.sensor_rows, geo.sensor_cols) if geo is not None else (b.rows, b.cols)
                    self.heat.set_empty_grid(er, ec, waiting)
                    self.hm_stats.setText(waiting + (" · " + _tr("ui.board.waiting_hint") if b.state == "idle" else ""))
                else:
                    self.heat.set_empty_grid(0, 0)
                    self.hm_stats.setText(_tr("msg.a041fe6128e3"))
            except Exception:
                self.hm_stats.setText(_tr("msg.a041fe6128e3"))
            self.hm_coord.setText("R— / C—")
            self.hm_value.setText("—")
            self.hm_meta.setText(_tr("msg.2f1b8df28ebc"))
            self.hm_ports.setText("—")
            self.hm_time.setText("—")
            self.hm_pressure.setText(_tr("msg.c2a8705381df"))
            self.hm_range.setText("—")
            self.hm_quality.setText("—")
            self.hm_caption.setText("")
            self.hm_caption.setToolTip("")
            self._arrange_heat_footer()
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
        self.hm_pressure.setText(self._current_pressure(code, ohm, point=(r + 1, c + 1)))
        # port role from wiring information (never guessed from COM names) | ZH: 来自接线信息的端口角色（从未从 COM 名称中猜出）
        info = view["info"] if view is not None else (b.info if b is not None else None)
        self.hm_ports.setText(self._port_text(info, r, c, view["direction"] if view else (b.session.direction if b and b.session else 1), geo=geo))
        qc = self._qcounts
        self._refresh_heat_stats(b, view, codes, rows, cols, qc)
        # marker when invalid | ZH: 标记无效时
        cap = _tr("msg.6461ca0d710d", _0=rows, _1=cols, _2=_tr("msg.b63d8b5e42b9") if (view is None and b is not None and b.source == 'sim') or (view and view['kind']=='demo') else (_tr("msg.8669fc9247cd") if view is None else _tr("msg.be78b2058534")))
        if self.heat.zoom > 1.0001:
            cap += " · " + _tr("ui.workspace.zoom_label", _0=int(round(self.heat.zoom * 100)))
        if view is None and sim and b is not None and getattr(b, "state", "") == "idle":
            cap += " · " + _tr("ui.board.stopped_last")
        try:
            if geo is not None and (geo.sensor_rows, geo.sensor_cols) != (int(geo.board_rows), int(geo.board_cols)):
                cap += " · " + _tr("ui.wiring.summary", _0=f"{geo.board_rows}×{geo.board_cols}", _1=f"{geo.sensor_rows}×{geo.sensor_cols}")
            if geo_err:
                cap += " · " + geo_err
        except Exception:
            pass
        self.hm_caption.setText(cap)
        self.hm_caption.setToolTip(cap)
        self._arrange_heat_footer()

    def _heat_sim_info_text(self, b, view) -> str:
        """ZH: 热图上方紧凑状态串：来源、板卡、接口、模式、方向、请求/确认/实收帧率；回放只标固定快照。 EN: Compact status above the heatmap: source, board, interface, mode, direction and requested/ACK/received rates; playback only names the fixed recorded snapshot."""
        if view is not None:
            kind = _tr("ui.board.view.demo") if view.get("kind") == "demo" else _tr("ui.board.view.replay")
            name = self.demo.name if view.get("kind") == "demo" and self.demo is not None else (Path(self.recording.path).name if self.recording is not None else "")
            return f"{kind} · {name} · {view.get('rows', 0)}x{view.get('cols', 0)} · {_tr('ui.board.replay_snapshot')}"
        if b is None:
            return ""
        parts = [_tr("ui.board.source.sim") if getattr(b, "source", "") == "sim" else _tr("ui.board.source.real"), self.engine.board_display(b)]
        iface = BC.connection_label(b)
        if iface and iface != "—":
            parts.append(iface)
        s = getattr(b, "session", None)
        if s is not None and getattr(s, "active", False):
            parts.append(P.MODE_NAMES.get(s.mode, str(s.mode)))
            parts.append("FWD" if int(s.direction) == 1 else "REV")
            if getattr(s, "single", False):
                parts.append(_tr("msg.6fe4ab9915ff"))
            parts.append(_tr("ui.board.rate.request", _0=f"{s.mhz_req / 1000:g} Hz"))
            parts.append(_tr("ui.board.rate.ack", _0=f"{s.mhz_ack / 1000:g} Hz"))
            parts.append(_tr("ui.board.rate.recv", _0=len(b.rate_times)))
        else:
            last_sess = getattr(b, "session", None)
            if last_sess is not None and getattr(b, "latest_codes", None) is not None:
                md = getattr(last_sess, "mode", 2)
                dr = int(getattr(last_sess, "direction", 1) or 1)
            else:
                md = self.mode_combo.currentData() if hasattr(self, "mode_combo") else 2
                dr = int(self.dir_combo.currentData() or 1) if hasattr(self, "dir_combo") else 1
            if md is not None:
                parts.append(P.MODE_NAMES.get(int(md), str(md)))
            parts.append("FWD" if dr == 1 else "REV")
            state = getattr(b, "state", "idle")
            if state == "idle":
                parts.append(_tr("ui.board.connected_idle"))
                if getattr(b, "latest_codes", None) is not None:
                    parts.append(_tr("ui.board.stopped_last"))
                else:
                    parts.append(_tr("ui.board.waiting_start"))
            else:
                parts.append(STATE_CN.get(state, state))
        return " · ".join(parts)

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
            fps = 0.0 if bool(getattr(getattr(self, "timeline", None), "view_paused", False)) else float(len(b.rate_times))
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
            tl = getattr(self, "timeline", None)
            meta = getattr(self, "_view_pause_meta", None)
            if bool(getattr(tl, "view_paused", False)) and isinstance(meta, dict) and meta.get("key") == b.key:
                return (_tr("msg.44cb1891316a", _0=meta.get("seq"), _1=meta.get("us"), _2=fmt_age(time.monotonic() - float(meta.get("host") or 0.0)))
                        + " · " + _tr("ui.timeline.live_paused_badge"))
            return (_tr("msg.44cb1891316a", _0=b.latest_seq, _1=b.latest_us, _2=fmt_age(time.monotonic() - b.latest_host)))
        return "—"

    @staticmethod
    def _port_text(info, r, c, direction, geo=None):
        if info is None:
            return "—"
        bd = getattr(info, "bidir", None)
        if bd is not None:
            try:
                if geo is not None:
                    br, bc = geo.sensor_to_board(int(r) + 1, int(c) + 1)
                    r, c = br - 1, bc - 1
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
            try:
                geo = AG.geometry_for_record(rec)
                idx = geo.board_flat_index(r + 1, c + 1)
            except Exception:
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
                try:
                    geo = self._geometry_for_b(b, view=view)
                    idx = geo.board_flat_index(r + 1, c + 1) if geo is not None else r * b.cols + c
                except Exception:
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
            self.health_title.setText(_tr("ui.health.summary"))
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
    # ------------------------------------------------------------------ exit drafts / save-as / crash recovery | ZH: 退出草稿/另存/崩溃恢复
    def _recover_crashed_drafts_startup(self):
        """ZH: 启动时只恢复自有草稿区中已死亡实例的草稿；不静默保存/删除，用非打断提示引导到记录页。 EN: On startup recover only dead-instance drafts in the own workspace; never silently saves/deletes and points to Records non-intrusively."""
        if getattr(self, "_closed", False):
            return
        store = getattr(self, "recording_store", None)
        if store is None:
            return
        try:
            res = store.recover_crashed_drafts()
        except Exception as exc:
            self._log("WARN", _tr("ui.rec.save.title"), "recover: " + type(exc).__name__ + ": " + str(exc))
            return
        self._startup_recovery = res
        try:
            n = len(getattr(res, "recovered", []) or [])
            if n:
                msg = _tr("ui.rec.crash.recovered", _0=n)
                self._log("WARN", _tr("ui.rec.save.title"), msg)
                self.rec_msg.setText(msg)
                try:
                    self.statusbar.showMessage(msg, 10000)
                except Exception:
                    pass
                self._refresh_recent_records()
        except Exception:
            pass

    def _exit_draft_summary(self):
        "ZH: 退出前汇总待保存/中断草稿与仍在录制的草稿（只读扫自有草稿区）。 EN: Summarize pending/interrupted and still-recording drafts before exit (read-only own workspace scan)."
        infos = self._pending_draft_infos()
        active_ids = set(getattr(self, "_active_recording_drafts", {}).keys())
        pending = [d for d in infos if str(getattr(d, "state", "")) in (RS.STATE_READY, RS.STATE_INTERRUPTED) and getattr(d, "draft_id", "") not in active_ids]
        active = [d for d in infos if getattr(d, "draft_id", "") in active_ids or str(getattr(d, "state", "")) in (RS.STATE_RECORDING, RS.STATE_ORGANIZING, RS.STATE_SAVING)]
        return pending, active

    def _ask_exit_drafts(self, pending, active):
        "ZH: 四选一退出对话框；关闭/Esc 等同取消退出。 EN: Four-way exit dialog; close/Esc equals Cancel exit."
        dlg = ExitDraftsDialog(self, pending, active)
        try:
            dlg.exec()
            return str(getattr(dlg, "action", "cancel") or "cancel")
        finally:
            dlg.deleteLater()

    def _handle_exit_draft_action(self, action: str) -> bool:
        """ZH: 按用户选择处理退出草稿；返回 True 才继续退出。保存后退出逐份显式保存；任一份稍后/失败即取消退出并保留草稿。 EN: Handle drafts per user choice; exit only when True. Save-and-exit saves each explicitly; any Later/failure cancels exit and keeps drafts."""
        store = getattr(self, "recording_store", None)
        if store is None:
            return True
        action = str(action or "cancel")
        if action == "cancel":
            return False
        if action not in ("save", "keep", "discard"):
            return False
        try:
            for key in list(getattr(self, "_active_recording_drafts", {}).keys()):
                b = self.engine.boards.get(key)
                abnormal = bool(b is None or getattr(b, "state", "") in ("disconnected", "lost"))
                self._finalize_active_recording(key, show_panel=False, reason="window_close", abnormal=abnormal)
        except Exception as exc:
            self.rec_msg.setText(_tr("ui.rec.exit.failed", _0=type(exc).__name__ + ": " + str(exc)))
            return False
        pending, _active = self._exit_draft_summary()
        if action == "keep":
            self._refresh_recent_records()
            return True
        if action == "discard":
            for d in pending:
                did = str(getattr(d, "draft_id", "") or "")
                try:
                    res = store.discard_draft(did, confirm=True)
                except Exception as exc:
                    res = None
                    detail = type(exc).__name__ + ": " + str(exc)
                else:
                    detail = getattr(res, "message", "") or getattr(res, "code", "")
                if res is None or not getattr(res, "ok", False):
                    self.rec_msg.setText(_tr("ui.rec.exit.failed", _0=detail or did))
                    self._log("ERROR", _tr("ui.rec.exit.title"), _tr("ui.rec.exit.failed", _0=detail or did))
                    return False
            self._refresh_recent_records()
            return True
        # save-and-exit: close existing non-modal panels, then save each draft explicitly
        for p in list(getattr(self, "_save_panels", {}).values()):
            try:
                p._closed_done = True
                p.hide()
                p.deleteLater()
            except Exception:
                pass
        self._save_panels = {}
        for d in pending:
            did = str(getattr(d, "draft_id", "") or "")
            try:
                panel = SaveRecordingPanel(self, store, did)
                panel.setModal(True)
                panel.exec()
                result = getattr(panel, "result", None)
                saved = bool(getattr(panel, "_saved", False) and getattr(result, "saved", False))
                index_pending = bool(saved and (getattr(result, "status", "") == "saved_index_pending" or getattr(result, "index_pending", False)))
                discarded = False
                if not saved:
                    try:
                        discarded = store.load_draft(did).state == RS.STATE_DISCARDED
                    except Exception:
                        discarded = False
                try:
                    panel.deleteLater()
                except Exception:
                    pass
                if not saved and not discarded:
                    self.rec_msg.setText(_tr("ui.rec.exit.failed", _0=did))
                    return False
                if index_pending:
                    msg = _tr("ui.rec.exit.saved_index_pending", _0=did)
                    self._log("WARN", _tr("ui.rec.save.title"), msg)
                    self.rec_msg.setText(msg)
            except Exception as exc:
                self.rec_msg.setText(_tr("ui.rec.exit.failed", _0=type(exc).__name__ + ": " + str(exc)))
                return False
        self._refresh_recent_records()
        return True

    def _resolve_save_as_source(self) -> str:
        "ZH: 另存为源：当前回放记录，或记录页中用户明确选中的最近正式记录。 EN: Save-as source: the current replay record, or a formal recent item explicitly selected on the Records page."
        try:
            rec = getattr(self, "recording", None)
            if rec is not None and getattr(rec, "path", None):
                return str(rec.path)
            if getattr(self, "page", None) == PAGE_REC and hasattr(self, "rec_list"):
                it = self.rec_list.currentItem()
                payload = it.data(Qt.UserRole) if it is not None else None
                if isinstance(payload, (tuple, list)) and len(payload) == 2:
                    kind, value = payload
                    if kind == "recent":
                        p = str(value)
                        if p and Path(p).is_dir():
                            return p
                    elif kind == "draft" and getattr(self, "recording_store", None) is not None:
                        dd = self.recording_store.load_draft(str(value))
                        if str(getattr(dd, "state", "")) == RS.STATE_SAVED and getattr(dd, "saved_path", ""):
                            return str(dd.saved_path)
        except Exception:
            pass
        return ""

    def _can_save_as_record(self) -> bool:
        return bool(self._resolve_save_as_source())

    def _save_as_record_command(self):
        "ZH: 正式记录另存为命令（文件菜单/Ctrl+Shift+S/记录页）；复制到新位置，不改源记录。 EN: Save-as command for a formal record (File menu/Ctrl+Shift+S/Records page); copies to a new target without touching the source."
        if self._exit_new_work_locked():
            return False
        store = getattr(self, "recording_store", None)
        src = self._resolve_save_as_source()
        if store is None or not src:
            self.rec_msg.setText(_tr("ui.rec.save_as.none"))
            self._log("INFO", _tr("ui.rec.save_as.title"), _tr("ui.rec.save_as.none"))
            return False
        dlg = SaveAsRecordDialog(self, store, src)
        try:
            dlg.exec()
            res = getattr(dlg, "result", None)
        finally:
            dlg.deleteLater()
        if res is not None and (getattr(res, "ok", False) or getattr(res, "saved", False)):
            self.rec_msg.setText(_tr("ui.rec.save_as.done", _0=getattr(res, "target_path", "")))
            self._refresh_recent_records()
            return True
        if res is not None:
            self.rec_msg.setText(_tr("ui.rec.save.failed", _0=getattr(res, "message", "") or getattr(res, "code", "failed")))
        return False

    def _open_record_dialog(self):
        """ZH: 打开已有正式记录；只有用户主动选择的有效记录才加入最近索引。 EN: Open an existing formal record; only a valid record explicitly chosen by the user is added to Recent."""
        start = str(self.settings.value("record/open_last_parent", "") or Path.home())
        p = QFileDialog.getExistingDirectory(self, _tr("ui.rec.open_existing"), start)
        if p:
            try:
                self.settings.setValue("record/open_last_parent", str(Path(p).parent)); self.settings.sync()
            except Exception:
                pass
            self._load_recording(p)

    def _load_recording(self, path, *, add_recent: bool = True):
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
        self._snapshot_live_view_for_media()
        self._close_recording_handle()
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
        # ZH: 用户主动打开的正式记录才进入最近索引；草稿目录永远不进入最近。 EN: Only a formal record opened by the user enters Recent; draft directories never do.
        if add_recent and getattr(self, "recording_store", None) is not None:
            try:
                drafts_root = str(Path(self.recording_store.drafts_dir).resolve()).lower()
                rp = str(Path(path).resolve()).lower()
                if not (rp == drafts_root or rp.startswith(drafts_root + os.sep)):
                    res = self.recording_store.add_recent(path, origin="opened")
                    if not getattr(res, "ok", False):
                        self.rec_msg.setText(_tr("ui.rec.save.index_pending", _0=getattr(res, "message", "") or getattr(res, "code", ""), _1=str(path)))
                    self._refresh_recent_records()
            except Exception:
                pass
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
        if not self.replay_playing:
            dur = self.recording.duration_s()
            if dur > 0 and self.replay_t >= dur - 1e-6:
                self.replay_t = 0.0
                self._set_replay_index(0, from_slider=True)
                self._heat_key = None
        self.replay_playing = not self.replay_playing
        self.replay_last = time.monotonic()
        self.rec_play_btn.setText(_tr("msg.130448bce675") if self.replay_playing else _tr("msg.21925350deba"))
        try:
            self.timeline.refresh_state()
        except Exception:
            pass

    def _replay_seek_ratio(self, ratio):
        "ZH: 从时间尺点击/拖动按比例定位记录帧（不改变播放状态）。 EN: Locate a recording frame by fraction from ruler click/drag (playback state unchanged)."
        rec = self.recording
        if rec is None:
            return
        try:
            r = max(0.0, min(1.0, float(ratio)))
        except Exception:
            return
        dur = float(rec.duration_s())
        self.replay_t = r * dur
        self._set_replay_index(rec.index_at_time(self.replay_t), from_slider=False)
        self._heat_key = None
        self.refresh()

    def _replay_step_frame(self, delta):
        "ZH: 逐帧前后移动并暂停播放；单帧记录保持不动。 EN: Step one frame forward/backward and pause playback; a single-frame record stays put."
        rec = self.recording
        if rec is None or rec.n <= 1:
            return
        self.replay_playing = False
        try:
            self.rec_play_btn.setText(_tr("msg.21925350deba"))
        except Exception:
            pass
        new_idx = max(0, min(rec.n - 1, int(self.replay_index) + int(delta)))
        self.replay_t = float(rec.time_seconds()[new_idx])
        self._set_replay_index(new_idx, from_slider=True)
        self._heat_key = None
        self.refresh()

    def _replay_jump(self, where):
        "ZH: 跳到记录首帧或末帧（单帧/空范围不移动）。 EN: Jump to first or last recording frame (no-op for single frame/empty range)."
        rec = self.recording
        if rec is None or rec.n <= 1:
            return
        self.replay_playing = False
        try:
            self.rec_play_btn.setText(_tr("msg.21925350deba"))
        except Exception:
            pass
        if str(where) == "first":
            self.replay_t = 0.0; idx = 0
        else:
            idx = rec.n - 1; self.replay_t = float(rec.duration_s())
        self._set_replay_index(idx, from_slider=True)
        self._heat_key = None
        self.refresh()

    def _replay_set_speed(self, value):
        "ZH: 设置回放倍速并同步时间轴组合框；不改采集或设备状态。 EN: Set replay speed and synchronise the timeline combo; capture/device state is untouched."
        try:
            v = float(value)
        except Exception:
            return
        if v not in (0.25, 0.5, 1.0, 2.0, 4.0, 8.0):
            return
        self._replay_speed = v
        try:
            idx = self.rec_speed.findData(v)
            if idx >= 0:
                self.rec_speed.blockSignals(True)
                self.rec_speed.setCurrentIndex(idx)
                self.rec_speed.blockSignals(False)
            self.replay_last = time.monotonic()
            self.timeline.refresh_state()
        except Exception:
            pass

    def _pending_draft_infos(self):
        "ZH: 读取未保存/待恢复/录制中草稿（只读扫描自有草稿区，不扫描用户主目录/旧记录目录）。 EN: Read unsaved/recoverable/recording drafts (read-only scan of the own workspace only; never scans home or old record folders)."
        store = getattr(self, "recording_store", None)
        if store is None:
            return []
        try:
            ds = store.scan_drafts(include_saved=False, include_empty=False)
        except Exception:
            return []
        out = []
        for d in ds:
            st = str(getattr(d, "state", "") or "")
            if st in (RS.STATE_RECORDING, RS.STATE_ORGANIZING, RS.STATE_READY, RS.STATE_SAVING, RS.STATE_INTERRUPTED):
                out.append(d)
        return out

    def _refresh_recent_records(self):
        """ZH: 记录页/欢迎页只显示“未保存草稿”和用户明确保存或打开过的最近索引；不扫描主目录或旧记录目录。 EN: Records/Welcome show only unsaved drafts plus the user-maintained Recent index of explicitly saved or opened records; never scans home or legacy folders."""
        if not hasattr(self, "rec_list"):
            return
        store = getattr(self, "recording_store", None)
        recent = []
        if store is not None:
            try:
                snap = store.read_recent_index()
                recent = [e for e in (snap.entries or []) if isinstance(e, dict) and e.get("path")]
            except Exception as exc:
                recent = []
                try:
                    self.rec_msg.setText(_tr("ui.rec.save.index_pending", _0=str(exc), _1=""))
                except Exception:
                    pass
        pending = self._pending_draft_infos()
        self.rec_list.blockSignals(True)
        self.rec_list.clear()
        for d in pending:
            st = str(getattr(d, "state", "") or "")
            label = str(getattr(d, "label", "") or getattr(d, "name_hint", "") or getattr(d, "draft_id", "") or "")
            if st == RS.STATE_INTERRUPTED or getattr(d, "incomplete", False):
                text = _tr("ui.rec.pending_interrupted", _0=label, _1=int(getattr(d, "frames", 0) or 0))
            elif st == RS.STATE_RECORDING:
                text = _tr("ui.rec.pending_recording", _0=label)
            else:
                text = _tr("ui.rec.pending_item", _0=label, _1=int(getattr(d, "frames", 0) or 0))
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, ("draft", str(getattr(d, "draft_id", ""))))
            it.setToolTip(str(getattr(d, "directory", "") or ""))
            self.rec_list.addItem(it)
        for e in recent[:30]:
            src_txt = _tr("ui.rec.save.source_sim") if str(e.get("source", "")) == "sim" else _tr("ui.rec.save.source_real")
            label = str(e.get("name") or Path(str(e.get("path", ""))).name)
            text = _tr("ui.rec.recent_item", _0=label, _1=src_txt, _2=int(e.get("frames", 0) or 0), _3=str(e.get("created_utc") or e.get("saved_utc") or ""))
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, ("recent", str(e.get("path", ""))))
            it.setToolTip(str(e.get("path", "")))
            self.rec_list.addItem(it)
        if self.rec_list.count() == 0:
            it = QListWidgetItem(_tr("ui.rec.recent_empty"))
            it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
            self.rec_list.addItem(it)
        self.rec_list.blockSignals(False)
        try:
            self.rec_info.setText(_tr("ui.rec.pending_title") + f": {len(pending)} · " + _tr("ui.welcome.recent") + f": {len(recent)}")
        except Exception:
            pass
        if hasattr(self, "welcome_recent"):
            self.welcome_recent.clear()
            for e in recent[:12]:
                src_txt = _tr("ui.rec.save.source_sim") if str(e.get("source", "")) == "sim" else _tr("ui.rec.save.source_real")
                label = str(e.get("name") or Path(str(e.get("path", ""))).name)
                it = QListWidgetItem(f"{label} · {src_txt} · {int(e.get('frames', 0) or 0)} · {str(e.get('created_utc') or e.get('saved_utc') or '')}")
                it.setData(Qt.UserRole, ("recent", str(e.get("path", ""))))
                it.setToolTip(str(e.get("path", "")))
                self.welcome_recent.addItem(it)
            if not recent:
                it = QListWidgetItem(_tr("ui.rec.recent_empty"))
                it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
                self.welcome_recent.addItem(it)

    def _recent_record_activated(self, item):
        payload = item.data(Qt.UserRole) if item is not None else None
        if isinstance(payload, (tuple, list)) and len(payload) == 2:
            kind, value = payload
            if kind == "draft":
                self._show_save_panel(str(value))
            elif kind == "recent":
                self._load_recording(str(value), add_recent=False)
            return
        if payload:
            self._load_recording(str(payload))

    def _clear_recent_records(self):
        "ZH: 只清空最近索引，不删除磁盘上的任何记录文件。 EN: Clear only the Recent index; never delete any recording files on disk."
        store = getattr(self, "recording_store", None)
        if store is not None:
            try:
                store.clear_recent()
            except Exception as exc:
                self.rec_msg.setText(_tr("ui.rec.save.failed", _0=str(exc)))
                return False
        self.rec_msg.setText(_tr("ui.rec.clear_recent_done"))
        self._refresh_recent_records()
        return True

    def _import_history_dialog(self):
        "ZH: 用户显式选择旧目录并勾选记录后才导入最近列表；不自动导入、不改写旧文件。 EN: Import only after the user explicitly chooses a legacy folder and checks records; no automatic import and no changes to old files."
        start = str(self.settings.value("record/open_last_parent", "") or Path.home())
        root = QFileDialog.getExistingDirectory(self, _tr("ui.rec.menu.import_history"), start)
        if not root:
            return False
        dlg = HistoryImportDialog(self, self.recording_store, root)
        try:
            dlg.exec()
            res = dlg.result
        finally:
            dlg.deleteLater()
        self._refresh_recent_records()
        if res is not None:
            self.rec_msg.setText(_tr("ui.rec.recent_item", _0=str(root), _1="", _2=0, _3="") if False else str(getattr(res, "message", "") or ""))
            return True
        return False

    def _save_recording_command(self):
        """ZH: 文件→保存记录…/Ctrl+S：优先保存当前板已结束草稿；仍在录制时明确询问“结束本次录制并保存”（取消不停止）；无草稿给出原因。 EN: File→Save Recording/Ctrl+S: prefer the current board’s ended draft; while recording ask explicitly to end-and-save (Cancel keeps recording); no draft reports a reason."""
        if getattr(self, "_exit_new_work_locked", lambda: False)():
            return False
        store = getattr(self, "recording_store", None)
        if store is None:
            self.rec_msg.setText(_tr("ui.rec.save_reason.none"))
            return False
        active = [b for b in list(self.engine.boards.values()) if getattr(b, "recorder", None) is not None or b.key in getattr(self, "_active_recording_drafts", {})]
        cur = self._current_board()
        target = None
        if cur is not None and cur in active:
            target = cur
        elif active:
            target = active[0]
        if target is not None:
            box = QMessageBox(self)
            box.setWindowTitle(_tr("ui.rec.save_prompt_recording"))
            box.setText(_tr("ui.rec.save_prompt_recording_body"))
            yes = box.addButton(_tr("ui.rec.save_end_and_save"), QMessageBox.AcceptRole)
            box.addButton(_tr("ui.rec.save.later"), QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is not yes:
                return False
            self._finalize_active_recording(target.key, show_panel=True, reason="save_command")
            return True
        pending = [d for d in self._pending_draft_infos() if str(getattr(d, "state", "")) in (RS.STATE_READY, RS.STATE_INTERRUPTED)]
        if not pending:
            self.rec_msg.setText(_tr("ui.rec.save_reason.none"))
            self._log("INFO", _tr("ui.rec.save.title"), _tr("ui.rec.save_reason.none"))
            return False
        chosen = None
        if cur is not None:
            for d in pending:
                if str((d.board or {}).get("key") or "") == str(cur.key):
                    chosen = d; break
        if chosen is None and len(pending) == 1:
            chosen = pending[0]
        if chosen is None:
            labels = [f"{getattr(d, "label", "") or d.draft_id} · {getattr(d, "frames", 0)} 帧" for d in pending]
            pick, ok = QInputDialog.getItem(self, _tr("ui.rec.save.title"), _tr("ui.rec.pending_title"), labels, 0, False)
            if not ok:
                return False
            chosen = pending[labels.index(pick)] if pick in labels else pending[0]
        self._show_save_panel(chosen.draft_id)
        return True

    # ------------------------------------------------------------------ CSV export (task 08) | ZH: CSV 导出（任务08）
    def _csv_export_available(self) -> bool:
        try:
            return bool(csv_export_available(self)[0])
        except Exception:
            return False

    def _csv_export_reason(self) -> str:
        try:
            return csv_export_available(self)[1] or _tr("ui.csv.reason.no_source")
        except Exception:
            return _tr("ui.csv.reason.no_source")

    def _csv_prefill(self, kind: str = "default") -> dict:
        "ZH: 热图/趋势/记录页/当前帧入口的统一预填（选中点、当前帧或整段；绝不改源）。 EN: Shared prefill for heat/trend/records/current-frame entries (selected point, current frame or full range; never mutates the source)."
        pre = {}
        rec = getattr(self, "recording", None)
        rec_key = f"record:{Path(rec.path)}" if rec is not None else None
        heat = getattr(self, "heat", None)
        sel_txt = ""
        if heat is not None:
            try:
                sel_txt = f"R{int(heat.sel_r) + 1:02d}C{int(heat.sel_c) + 1:02d}"
            except Exception:
                sel_txt = ""
        if kind == "frame":
            if rec_key:
                pre.update({"source_key": rec_key, "content": "frame", "frame_index": int(getattr(self, "replay_index", 0) or 0)})
            else:
                pre.update({"source_key": "current_frame", "content": "frame"})
        elif kind == "points":
            if rec_key:
                pre["source_key"] = rec_key
            pre.update({"content": "points", "points_text": sel_txt})
        elif kind == "full":
            if rec_key:
                pre["source_key"] = rec_key
            pre.update({"content": "full_array", "layout": "wide"})
        elif kind == "range":
            if rec_key:
                pre["source_key"] = rec_key
            pre.update({"content": "range"})
        return pre

    def _open_csv_export(self, source=None, prefill=None, **kwargs):
        "ZH: 打开独立 CSV 导出向导（非模态、不发布草稿、不加最近记录）；文件菜单/命令面板/记录页/热图/趋势/帧率预算均走这里。 EN: Open the standalone CSV export wizard (modeless, never publishes drafts or adds Recent); shared by File menu/palette/Records/Heat/Trend/rate budget."
        try:
            if self._exit_new_work_locked():
                return None
        except Exception:
            pass
        ok, why = self._csv_export_available(), self._csv_export_reason()
        if not ok:
            try:
                self.rec_msg.setText(why)
                self._log("INFO", _tr("ui.csv.title"), why)
            except Exception:
                pass
            return None
        pre = self._csv_prefill(str(source or "default"))
        if isinstance(prefill, dict):
            pre.update({k: v for k, v in prefill.items() if v is not None})
        pre.update({k: v for k, v in kwargs.items() if v is not None})
        try:
            return open_csv_export_dialog(self, self, prefill=pre or None)
        except Exception as exc:
            try:
                self.rec_msg.setText(_tr("ui.csv.result.failed", _0=type(exc).__name__ + ": " + str(exc)))
                self._log("ERROR", _tr("ui.csv.title"), type(exc).__name__ + ": " + str(exc))
            except Exception:
                pass
            return None

    def _on_csv_dialog_finished(self, dlg) -> None:
        try:
            self._csv_export_dialogs = [d for d in getattr(self, "_csv_export_dialogs", []) if d is not dlg and d is not None]
        except Exception:
            pass
        try:
            dlg.deleteLater()
        except Exception:
            pass

    def on_csv_exported(self, res) -> None:
        "ZH: 导出完成回调：只记录结果路径/状态；不发布草稿、不改最近记录、不停止采集。 EN: Export-finished callback: reports path/result only; never publishes drafts, changes Recent or stops capture."
        try:
            if getattr(res, "ok", False):
                paths = list(getattr(res, "csv_paths", []) or [])
                if getattr(res, "mode", "") == "directory" and paths:
                    loc = str(Path(paths[0]).parent)
                else:
                    loc = paths[0] if paths else str(getattr(res, "target_dir", ""))
                elapsed = float(getattr(res, "elapsed_s", 0.0) or 0.0)
                msg = _tr("ui.csv.result.ok", _0=int(getattr(res, "frames_exported", 0) or 0),
                          _1=int(getattr(res, "data_rows", 0) or 0), _2=int(getattr(res, "files_count", 0) or 0),
                          _3=f"{elapsed:.2f} s", _4=loc)
                self.rec_msg.setText(msg)
                self._log("INFO", _tr("ui.csv.title"), msg)
            else:
                msg = str(getattr(res, "message", "") or getattr(res, "code", "") or "")
                self.rec_msg.setText(_tr("ui.csv.result.failed", _0=msg))
                self._log("WARN", _tr("ui.csv.title"), _tr("ui.csv.result.failed", _0=msg))
        except Exception:
            pass

    def _open_csv_export_heat(self, kind: str = "frame"):
        return self._open_csv_export(kind)

    def _open_board_raw_dialog(self):
        "ZH: 只读板端原始 12x12 诊断页（13；未接灰显）；不改映射、不发命令。 EN: Read-only raw board 12x12 diagnostic dialog (13; unused greyed); never changes mapping or sends commands."
        try:
            from .board_raw_dialog import open_board_raw_dialog
        except Exception as exc:
            self._log("WARN", _tr("ui.board_raw.title") if False else "board_raw", str(exc))
            return None
        try:
            b = self._current_board()
            view = self._replay_view()
            geo = None
            raw = None
            board_label = ""
            try:
                geo = self._geometry_for_b(b, view=view, prefer_applied=True)
            except Exception as exc:
                geo_err = str(exc)
            else:
                geo_err = ""
            if view is not None:
                raw = view.get("codes")
                if view.get("kind") == "record" and self.recording is not None:
                    board_label = Path(self.recording.path).name + " · " + _tr("ui.board.view.replay")
                else:
                    board_label = _tr("ui.board.view.demo")
            elif b is not None:
                raw = getattr(b, "latest_codes", None)
                board_label = self.engine.board_display(b)
            if geo is None:
                try:
                    geo = AG.identity_geometry(int(getattr(b, "rows", 12) or 12), int(getattr(b, "cols", 12) or 12))
                except Exception:
                    geo = AG.identity_geometry(12, 12)
            if geo_err:
                self._log("WARN", _tr("ui.board_raw.title"), geo_err)
            sensor_label = ""
            if (geo.sensor_rows, geo.sensor_cols) != (geo.board_rows, geo.board_cols):
                sensor_label = f"{geo.sensor_rows}×{geo.sensor_cols}"
            dlg = open_board_raw_dialog(self, geo, raw, board_label=board_label or _tr("ui.board_raw.title"),
                                        sensor_label=sensor_label, theme_colors=self.colors, show=True)
            self._board_raw_dialog = dlg
            return dlg
        except Exception as exc:
            self._log("WARN", _tr("ui.board_raw.title"), type(exc).__name__ + ": " + str(exc))
            return None

    # ------------------------------------------------------------------ wiring / profile / gesture integration (10 / 10B / 12 / 13)
    def _wiring_preset_list(self):
        try:
            return self._wiring_store().list()
        except Exception:
            return []

    def _wiring_store(self):
        store = getattr(self, "wiring_preset_store", None)
        if store is None:
            store = WM.WiringPresetStore()
            self.wiring_preset_store = store
        return store

    def _profile_sensor_size_for_b(self, b):
        "ZH: 仅来自活动传感器档案的样片尺寸（不含待生效映射），用于应用映射时核对目标样片。 EN: Sensor size from the active sensor profile only (not a pending mapping), used to verify the target sensor when applying a mapping."
        if b is None:
            return None
        snap = getattr(b, "sensor_profile_snapshot", None)
        prof = snap.get("profile") if isinstance(snap, dict) else None
        for src in (prof, snap):
            if isinstance(src, dict):
                sr, sc = src.get("sensor_rows"), src.get("sensor_cols")
                if not (sr and sc):
                    sr, sc = src.get("rows"), src.get("cols")
                if sr and sc:
                    try:
                        return int(sr), int(sc)
                    except Exception:
                        pass
        return None

    def _sensor_size_for_b(self, b):
        "ZH: 当前板关联的样片尺寸（档案/活动映射/几何）；未选样片或恒等时返回 None/板端尺寸。 EN: Sensor sample size associated with the board (profile/active mapping/geometry); None when unknown/identity."
        if b is None:
            return None
        ps = self._profile_sensor_size_for_b(b)
        if ps is not None:
            return ps
        # P0: 只表示“下一次 START 的配置尺寸”，绝不回落到上一会话的 wiring_active / sensor_wiring 旧快照。
        obj = getattr(b, "wiring_map_applied", None)
        if obj is not None and hasattr(obj, "sensor_rows"):
            try:
                return int(obj.sensor_rows), int(obj.sensor_cols)
            except Exception:
                pass
        s = getattr(b, "wiring_applied_snapshot", None)
        if isinstance(s, dict) and s.get("sensor_rows") and s.get("sensor_cols"):
            try:
                return int(s["sensor_rows"]), int(s["sensor_cols"])
            except Exception:
                pass
        pend = getattr(b, "wiring_pending", None)
        if isinstance(pend, dict) and pend and not (str(pend.get("schema") or "") == "arrayreader.wiring.pending/1" and str(pend.get("kind") or "") == "identity"):
            if pend.get("sensor_rows") and pend.get("sensor_cols"):
                try:
                    return int(pend["sensor_rows"]), int(pend["sensor_cols"])
                except Exception:
                    pass
        sz = getattr(b, "sensor_size", None)
        try:
            if isinstance(sz, dict):
                r, c = sz.get("rows"), sz.get("cols")
            elif isinstance(sz, (tuple, list)) and len(sz) >= 2:
                r, c = sz[0], sz[1]
            else:
                r = c = None
            if r and c:
                return int(r), int(c)
        except Exception:
            pass
        return None

    def _wiring_lock_reason(self, b):
        "ZH: 当前不能应用/修改接线的原因（录制、回放、忙、安装退出保护等）。 EN: Why wiring cannot be applied now (recording, replay, busy, installer exit lock, ...)."
        if b is None:
            return str(_tr("ui.wiring.host.no_target"))
        if getattr(b, "recorder", None) is not None or getattr(b, "key", None) in getattr(self, "_active_recording_drafts", {}):
            return str(_tr("ui.wiring.host.recording_locked"))
        if getattr(self, "demo", None) is not None or getattr(self, "recording", None) is not None:
            return str(_tr("ui.wiring.host.replay_locked"))
        if getattr(b, "state", "idle") in ("starting", "stopping", "stop_unconfirmed") or getattr(b, "rate_change", None) is not None:
            return str(_tr("ui.wiring.host.busy_locked"))
        if getattr(self, "_install_exit_in_progress", False):
            return str(_tr("ui.wiring.host.exit_locked"))
        if getattr(b, "conflict", "") or getattr(b, "readonly_reason", ""):
            return str(getattr(b, "conflict", "") or getattr(b, "readonly_reason", ""))
        return ""

    def _sync_wiring_sidebar(self):
        try:
            if not hasattr(self, "wiring_status"):
                return
            from .mainwindow_wiring_host import _mapping_from_board
            b = self._current_board()
            text = _tr("ui.wiring.sidebar.none")
            sig = ("none",)
            if b is not None:
                applied = _mapping_from_board(b)
                sensor = self._sensor_size_for_b(b)
                pending = bool(applied is not None
                               and getattr(b, "wiring_active", None) is not getattr(b, "wiring_applied_snapshot", object())
                               and getattr(b, "state", "idle") in ("capturing", "waiting_first"))
                if applied is not None:
                    nm = str(getattr(applied, "name", "") or getattr(applied, "mapping_id", "") or "")
                    if nm:
                        text = _tr("ui.wiring.sidebar.applied", _0=nm)
                    else:
                        text = _tr("ui.wiring.sidebar.applied_unnamed")
                    if pending:
                        text += " · " + _tr("ui.wiring.sidebar.pending")
                if sensor is not None and sensor != (int(getattr(b, "rows", 0) or 0), int(getattr(b, "cols", 0) or 0)):
                    text += f" · {sensor[0]}×{sensor[1]}"
                sig = (b.key, id(applied), str(getattr(applied, "name", "") if applied is not None else ""),
                       str(getattr(applied, "mapping_id", "") if applied is not None else ""),
                       int(getattr(applied, "mapping_version", 0) or 0) if applied is not None else 0,
                       sensor, pending, str(getattr(b, "state", "")), str(getattr(b, "uid_hex", "")))
            if sig != getattr(self, "_wiring_status_sig", None):
                self._wiring_status_sig = sig
                self.wiring_status.setText(text)
                self.wiring_status.setToolTip(text)
        except Exception:
            pass

    def _open_wiring_editor(self, *, board_key=None, mode: str = "manual"):
        "ZH: 打开端口接线映射编辑器（非模态；只读当前数据，应用必须用户确认）。 EN: Open the port wiring editor (modeless; reads current data; apply requires explicit user confirmation)."
        try:
            if board_key and board_key in self.engine.boards and board_key != self.selected_key:
                self._select_board(board_key)
            existing = getattr(self, "_wiring_dialog", None)
            if existing is not None:
                try:
                    if existing.isVisible():
                        existing.raise_()
                        existing.activateWindow()
                        return existing
                except Exception:
                    pass
            from .mainwindow_wiring_host import MainWindowWiringHost
            from .wiring_editor import WiringEditorDialog
            host = MainWindowWiringHost(self)
            dlg = WiringEditorDialog(host, self)
            dlg.setWindowModality(Qt.NonModal)
            dlg.setAttribute(Qt.WA_DeleteOnClose, False)
            try:
                dlg.panel.apply_theme(self.colors, int(getattr(self, "font_scale", 100) or 100))
            except Exception:
                pass
            try:
                dlg.panel.applied.connect(self._on_wiring_applied)
                dlg.finished.connect(lambda _r=0, d=dlg: self._on_wiring_dialog_finished(d))
            except Exception:
                pass
            self._wiring_dialog = dlg
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            return dlg
        except Exception as exc:
            self._log("ERROR", _tr("ui.wiring.title"), type(exc).__name__ + ": " + str(exc))
            return None

    def _open_wiring_from_profile(self, board_key, mode: str = "manual", *, sensor_rows=None, sensor_cols=None):
        """ZH: 12 新建样片流程的嵌套“选择接线”入口（修复 P1）：模态打开独立草稿编辑器（目标 = 新样片尺寸），
        仅当用户显式点击“使用这份接线”、草稿校验通过且（swipe 模式）候选已通过核对并确认时返回自包含引用；
        取消/Esc/X/关闭/未点击/无候选一律返回 None。嵌套宿主绝不调用 apply_mapping，本板活动配置/记录/预设保持不变。
        EN: Nested wiring pick entry for the 12 new-profile flow (P1 repair): opens the editor modally on an independent
        draft (target = new sample size).  Returns a self-contained ref only after the explicit “Use this wiring” click on
        a valid draft (and, for swipe, a verified + user-confirmed candidate); cancel/Esc/X/close/no click/no candidate
        returns None.  The nested host never calls apply_mapping, so board config/records/presets stay untouched."""
        try:
            if board_key in self.engine.boards and board_key != self.selected_key:
                self._select_board(board_key)
            b = self.engine.boards.get(board_key)
            if b is None:
                return None
            from .mainwindow_wiring_host import NestedProfileWiringHost
            from .wiring_editor import WiringEditorDialog
            sr = int(sensor_rows) if sensor_rows else None
            sc = int(sensor_cols) if sensor_cols else None
            if not (sr and sc):
                try:
                    sz = self._sensor_size_for_b(b)
                except Exception:
                    sz = None
                if sz:
                    sr = int(sr or sz[0])
                    sc = int(sc or sz[1])
            host = NestedProfileWiringHost(self, sensor_rows=sr, sensor_cols=sc)
            target = host._target_for(board_key)
            if target is None:
                return None
            draft = None
            try:
                facts = target.facts()
                br = int(getattr(facts, "rows", 0) or getattr(target, "rows", 12) or 12)
                bc = int(getattr(facts, "cols", 0) or getattr(target, "cols", 12) or 12)
                tsr = int(sr or target.sensor_rows or br)
                tsc = int(sc or target.sensor_cols or bc)
                # ZH: 嵌套选择从独立草稿开始，不读取本板已应用映射/上一会话快照；9×9 用逻辑前 9 路，12×12 用恒等。
                # EN: Nested pick starts from an independent draft, never the board's applied map/previous session;
                # 9x9 uses logical first-9 and 12x12 full identity.
                if (tsr, tsc) == (br, bc):
                    base = WM.WiringMap.identity(board=facts, source="profile_pick")
                else:
                    base = WM.WiringMap.logical_first(facts, tsr, tsc, source="profile_pick")
                draft = WM.MappingDraft(facts, base=base, board_revision=target.revision)
            except Exception:
                draft = None
            pick_mode = "swipe" if str(mode) == "swipe" else "manual"
            # P1: swipe 路线在编辑器显示后立即打开向导；用构造前登记的 0ms 单次定时器，避免编辑器构建耗时
            # 把准备页打开推迟到父窗口/脚本的取消计时之后（导致准备页从未真正出现）。
            # EN: For the swipe route open the wizard as soon as the editor is shown; a 0ms single-shot
            # registered before construction prevents editor build time from delaying it past the parent's cancel timer.
            holder = {}
            if pick_mode == "swipe":
                try:
                    from PySide6.QtCore import QTimer as _QT

                    def _open_gesture_when_ready(_tries=0):
                        d = holder.get("dlg")
                        if d is None:
                            if _tries < 300:
                                _QT.singleShot(10, lambda: _open_gesture_when_ready(_tries + 1))
                            return
                        try:
                            d.panel.open_gesture()
                        except Exception:
                            pass

                    _QT.singleShot(0, _open_gesture_when_ready)
                except Exception:
                    pass
            dlg = WiringEditorDialog(host, self, draft=draft, profile_pick=True, pick_mode=pick_mode)
            holder["dlg"] = dlg
            dlg.setWindowModality(Qt.ApplicationModal)
            try:
                dlg.panel.apply_theme(self.colors, int(getattr(self, "font_scale", 100) or 100))
            except Exception:
                pass
            self._wiring_dialog = dlg
            try:
                dlg.exec()
            finally:
                self._wiring_dialog = None
                self._heat_key = None
                self._wiring_status_sig = None
                try:
                    self._sync_wiring_sidebar()
                    self.refresh()
                except Exception:
                    pass
            # ZH: 只有用户显式“使用这份接线”才会置 result_confirmed；取消/Esc/X/关闭/未点击/无候选都返回 None。
            # EN: Only the explicit Use action sets result_confirmed; cancel/Esc/X/close/no click/no candidate -> None.
            if not bool(getattr(dlg, "result_confirmed", False)):
                return None
            snap = None
            try:
                snap = dlg.result_snapshot()
            except Exception:
                snap = None
            if not isinstance(snap, dict) or not snap:
                return None
            src = str(getattr(dlg, "result_source", "") or pick_mode)
            if src not in ("manual", "swipe"):
                src = pick_mode
            import arrayreader.sensor_profiles as SP
            return SP.build_wiring_ref(
                snap, preset_id=str(snap.get("mapping_id", "") or ""),
                preset_version=(snap.get("mapping_version", 1) or 1),
                name=str(snap.get("name", "") or ""),
                source=src, adapter="",
                verified_utc=WM.now_utc(), geometry=None, confirmed=True)
        except Exception as exc:
            self._log("ERROR", _tr("ui.wiring.title"), type(exc).__name__ + ": " + str(exc))
            return None

    def _on_wiring_dialog_finished(self, dlg):
        if getattr(self, "_wiring_dialog", None) is dlg:
            self._wiring_dialog = None
        try:
            self._heat_key = None
            self._wiring_status_sig = None
            self._sync_wiring_sidebar()
            if hasattr(self, "sensor_profile_panel"):
                try:
                    self.sensor_profile_panel.sync()
                except Exception:
                    pass
            self.refresh()
        except Exception:
            pass

    def _on_wiring_applied(self, mapping):
        try:
            self._heat_key = None
            self._wiring_status_sig = None
            self._sync_wiring_sidebar()
            self.refresh()
        except Exception:
            pass

    def _apply_wiring_mapping(self, target, mapping, snapshot):
        """ZH: 原子应用接线映射：校验目标连接代次/锁定条件；录制/回放/忙时拒绝；采集中只登记下次手动开始生效，
        绝不隐式 STOP；空闲且无旧帧时立即按新映射显示；有旧帧时保留旧帧映射直到下次开始；绝不改记录。"""
        if target is None:
            return False, _tr("ui.wiring.host.no_target")
        key = str(getattr(target, "key", "") or "")
        b = self.engine.boards.get(key)
        if b is None:
            return False, _tr("ui.wiring.host.target_changed")
        if getattr(target, "uid_hex", "") and getattr(b, "uid_hex", "") and target.uid_hex != b.uid_hex:
            return False, _tr("ui.wiring.host.target_changed")
        info = getattr(b, "info", None)
        if info is None:
            return False, _tr("ui.wiring.host.no_info")
        if getattr(target, "boot", None) is not None and getattr(info, "boot", None) != getattr(target, "boot", None):
            return False, _tr("ui.wiring.host.target_changed")
        s_now = getattr(b, "session", None)
        sid_now = int(s_now.sid) if (s_now is not None and getattr(s_now, "active", False)) else None
        sid_was = getattr(target, "session_sid", None)
        if sid_was is not None and sid_now is not None and int(sid_was) != sid_now:
            return False, _tr("ui.wiring.host.target_changed")
        lock = self._wiring_lock_reason(b)
        if lock:
            return False, lock
        profile_sensor = self._profile_sensor_size_for_b(b)
        map_sensor = (int(mapping.sensor_rows), int(mapping.sensor_cols))
        try:
            if profile_sensor is not None and map_sensor != tuple(profile_sensor):
                return False, _tr("ui.wiring.host.sensor_mismatch", _0=f"{profile_sensor[0]}×{profile_sensor[1]}",
                                  _1=f"{map_sensor[0]}×{map_sensor[1]}")
            snap = dict(snapshot) if isinstance(snapshot, dict) else mapping.snapshot()
            geo = AG.geometry_for_board(info, snap, expected_sensor=(profile_sensor or map_sensor))
        except Exception as exc:
            return False, _tr("ui.wiring.host.invalid", _0=str(exc))
        state = str(getattr(b, "state", "idle") or "idle")
        active = state in ("capturing", "waiting_first")
        try:
            b.wiring_map_applied = mapping
            b.wiring_applied_snapshot = snap
            b.wiring_applied_name = str(getattr(mapping, "name", "") or "")
            b.wiring_applied_preset_id = str(getattr(mapping, "mapping_id", "") or "")
            b.wiring_applied_preset_version = int(getattr(mapping, "mapping_version", 1) or 1)
            b.wiring_pending = None
            if not active and getattr(b, "latest_codes", None) is None:
                # ZH: 空闲且没有旧帧：立即按新映射显示/导出；下一次 START 时再冻结同一快照。 EN: Idle with no old frames: display/export the new mapping immediately; the same snapshot is frozen at the next START.
                b.wiring_active = snap
            # 采集中或有旧帧：wiring_active 保留旧会话快照；下一次手动 START 时由引擎冻结 pending。
            self._heat_key = None
            self._wiring_status_sig = None
            self._sync_wiring_sidebar()
            self.refresh()
        except Exception as exc:
            return False, _tr("ui.wiring.host.apply_failed") + "：" + str(exc)
        name = str(getattr(mapping, "name", "") or getattr(mapping, "mapping_id", "") or f"{geo.sensor_rows}×{geo.sensor_cols}")
        tname = f"{getattr(target, 'label', key)} · {name}"
        if active:
            msg = _tr("ui.wiring.host.applied_next_start") + " · " + tname
        elif getattr(b, "latest_codes", None) is not None:
            msg = _tr("ui.wiring.host.applied_old_frames", _0=tname)
        else:
            msg = _tr("ui.wiring.host.applied_idle", target=tname)
        self._log("INFO", _tr("ui.wiring.title"), msg)
        return True, msg

    def _gesture_recommended_rate(self, b):
        info = getattr(b, "info", None)
        rows = int(getattr(info, "rows", 0) or getattr(b, "rows", 12) or 12) if info is not None else 12
        cols = int(getattr(info, "cols", 0) or getattr(b, "cols", 12) or 12) if info is not None else 12
        rate = 10.0 if rows * cols >= 32 * 32 else 100.0
        try:
            cap = self.engine.rate_capability(b.key, int(self.mode_combo.currentData() or 2), int(self.dir_combo.currentData() or 1))
            lim = float(cap.limit_mhz) / 1000.0 if getattr(cap, "limit_mhz", 0) else None
            if lim and lim >= 1.0 and rate > lim:
                rate = float(int(lim))
        except Exception:
            pass
        return max(1.0, float(rate))

    def _gesture_target_config_for_editor(self, editor, host_target=None):
        """ZH: 从接线编辑器当前草稿推导划线向导的预填目标（修复 P1）：实际样片尺寸 + 已知活动通道集合；
        草稿里确实未定的线（UNDETERMINED）绝不静默假定为“前 N 路”，而以未知集合模式交给向导检测并请用户确认。
        EN: Derive the swipe-wizard prefill from the wiring editor's current draft (P1 repair): actual sample size plus
        known active channel sets.  Truly undetermined lines (UNDETERMINED) are never silently assumed to be the
        first N; the wizard receives unknown-set mode and must detect and have the user confirm them."""
        out = {}
        panel = editor
        if panel is not None and not hasattr(panel, "draft") and hasattr(panel, "panel"):
            panel = panel.panel
        draft = getattr(panel, "draft", None)
        facts = None
        try:
            facts = getattr(draft, "board", None) or (host_target.facts() if host_target is not None else None)
        except Exception:
            facts = None
        br = int(getattr(facts, "rows", 0) or getattr(host_target, "rows", 0) or 12)
        bc = int(getattr(facts, "cols", 0) or getattr(host_target, "cols", 0) or 12)
        tr = int(getattr(draft, "sensor_rows", 0) or 0) if draft is not None else 0
        tc = int(getattr(draft, "sensor_cols", 0) or 0) if draft is not None else 0
        if not tr or not tc:
            tr = int(getattr(host_target, "sensor_rows", 0) or br)
            tc = int(getattr(host_target, "sensor_cols", 0) or bc)
        out.update({"target_rows": tr, "target_cols": tc})
        if (tr, tc) == (br, bc):
            # ZH: 全尺寸板：沿用向导全尺寸行为（已知集合不参与）。
            # EN: Full-size board: keep the wizard's full-size behaviour (known sets do not apply).
            return out
        rows_t = list(getattr(draft, "row_targets", []) or []) if draft is not None else []
        cols_t = list(getattr(draft, "col_targets", []) or []) if draft is not None else []
        undet = getattr(WM, "UNDETERMINED", "undetermined")

        def _split(targets, dim):
            known = []
            unknown = False
            for i in range(dim):
                v = targets[i] if i < len(targets) else undet
                if v == undet:
                    unknown = True
                elif v is not None:
                    known.append(i + 1)
            return known, unknown

        kr, ur = _split(rows_t, br)
        kc, uc = _split(cols_t, bc)
        if ur or uc:
            # ZH: 任一组存在未定通道 → 向导进入“未知活动集合”模式，不假定前 N 路；由检测/用户确认补齐。
            # EN: Any undetermined line -> unknown active-set mode; first-N is never assumed, detection/user confirmation is required.
            out["active_mode"] = "unknown"
            out["known_rows"] = None if ur else kr
            out["known_cols"] = None if uc else kc
        else:
            out["active_mode"] = "known"
            out["known_rows"] = kr
            out["known_cols"] = kc
        return out

    def _open_gesture_wizard(self, *, target=None, editor=None):
        "ZH: 打开 10B 划线识别向导；临时会话由向导自己启动并在结束/取消时停止，不录制、不改旧帧。 EN: Open the 10B swipe recognition wizard; the temporary session is owned/stopped by the wizard and never recorded or applied to old frames."
        try:
            from .mainwindow_wiring_host import MainWindowWiringHost
            from .wiring_gesture_wizard import EngineGestureHost, open_gesture_wizard
            key = str(getattr(target, "key", "") or "") if target is not None else str(self.selected_key or "")
            b = self.engine.boards.get(key)
            if b is None or getattr(b, "info", None) is None:
                self._log("WARN", _tr("ui.gesture.title"), _tr("ui.gesture.reason.no_board"))
                return None
            existing = getattr(self, "_gesture_dialog", None)
            if existing is not None:
                try:
                    if existing.isVisible():
                        existing.raise_()
                        existing.activateWindow()
                        return existing
                except Exception:
                    pass
            host_target = target if target is not None else MainWindowWiringHost(self)._target_for(key)
            if host_target is None:
                return None
            ge = self._current_geometry_error(b)
            if ge:
                self._log("WARN", _tr("ui.gesture.title"), ge)
                return None
            rate = self._gesture_recommended_rate(b)
            mode = int(self.mode_combo.currentData() or 2)
            direction = int(self.dir_combo.currentData() or 1)
            facts = host_target.facts()

            def _candidate_ready(cand):
                if not bool(getattr(cand, "check_passed", False)):
                    return _tr("ui.gesture.block.check_required")
                if bool(getattr(cand, "size_provisional", False)):
                    return _tr("ui.gesture.block.size_provisional")
                if bool(getattr(cand, "has_conflict", False)):
                    return _tr("ui.gesture.block.conflict")
                if not bool(getattr(cand, "mapping_complete", False)):
                    return _tr("ui.gesture.block.incomplete")
                if bool(getattr(cand, "axis_swap", False)) and not bool(getattr(cand, "axis_swap_confirmed", False)):
                    return _tr("ui.gesture.block.axis_swap_unconfirmed")
                if bool(getattr(cand, "unused_required", False)) and not bool(getattr(cand, "unused_confirmed", False)):
                    return _tr("ui.gesture.block.unused_unconfirmed")
                return ""

            def apply_handler(cand):
                if editor is not None:
                    panel = editor if hasattr(editor, "load_gesture_candidate") else getattr(editor, "panel", editor)
                    # ZH: 只有通过独立核对且用户显式确认（向导 apply）的候选才进入草稿并标记 swipe 来源；
                    # 直接调用宿主/未核对候选不会生成 confirmed 结果。
                    # EN: Only a candidate that passed the independent check and was explicitly confirmed by the user
                    # (wizard apply) enters the draft and is marked swipe; raw host calls/unverified candidates never do.
                    block = _candidate_ready(cand)
                    if block:
                        return False, _tr("ui.gesture.error.apply_blocked", reason=block)
                    try:
                        ok = panel.load_gesture_candidate(cand, confirmed=True)
                    except Exception as exc:
                        return False, str(exc)
                    if ok:
                        return True, _tr("ui.gesture.host.loaded_draft")
                    return False, getattr(panel, "last_error", "") or _tr("ui.gesture.error.apply_failed")
                try:
                    m = WM.mapping_from_gesture_candidate(cand, board=facts, confirm_unused=None)
                except Exception as exc:
                    return False, str(exc)
                t2 = MainWindowWiringHost(self)._target_for(key) or host_target
                return self._apply_wiring_mapping(t2, m, m.snapshot())

            def preset_handler(cand, name):
                try:
                    m = WM.mapping_from_gesture_candidate(cand, board=facts, confirm_unused=None)
                    pr = self._wiring_store().create(name, m, tags=("gesture",),
                                                     recommendation=(dict(host_target.recommendation or {}) or None))
                    return True, _tr("ui.gesture.info.preset_saved", name=pr.name)
                except Exception as exc:
                    return False, str(exc)

            host = EngineGestureHost(self.engine, key, label=host_target.label, mode=mode, direction=direction,
                                     rate_hz=rate, recommended_rate_hz=rate,
                                     apply_handler=apply_handler, preset_handler=preset_handler)
            panel_kwargs = {}
            try:
                if editor is not None:
                    panel_kwargs = dict(self._gesture_target_config_for_editor(editor, host_target) or {})
            except Exception:
                panel_kwargs = {}
            # ZH: 预填实际目标尺寸/已知通道集合（P1）：9×9 不再显示 12×12；未知通道保留为未知。
            # EN: Prefill the actual target size/known channel sets (P1): 9x9 no longer shows 12x12; unknown lines stay unknown.
            dlg = open_gesture_wizard(host, parent=self, modal=True, **panel_kwargs)
            try:
                dlg.finished.connect(lambda _r=0, d=dlg: self._on_gesture_dialog_finished(d))
            except Exception:
                pass
            self._gesture_dialog = dlg
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            return dlg
        except Exception as exc:
            self._log("ERROR", _tr("ui.gesture.title"), type(exc).__name__ + ": " + str(exc))
            return None

    def _on_gesture_dialog_finished(self, dlg):
        if getattr(self, "_gesture_dialog", None) is dlg:
            self._gesture_dialog = None
        try:
            self._heat_key = None
            self._wiring_status_sig = None
            self._sync_wiring_sidebar()
            self._sync_rate_editor()
            self.refresh()
        except Exception:
            pass

    # ------------------------------------------------------------------ profile (12) hooks
    def _on_profile_message(self, level, text):
        try:
            self._log({"error": "ERROR", "warn": "WARN", "ok": "INFO"}.get(str(level), "INFO"),
                      _tr("ui.profile.title"), str(text))
        except Exception:
            pass

    def _after_profile_applied(self):
        try:
            self._heat_key = None
            self._wiring_status_sig = None
            self._sync_wiring_sidebar()
            self.refresh()
        except Exception:
            pass

    def _sensor_context_for_recording(self, b):
        "ZH: 录制/CSV 冻结上下文：活动几何映射 + 当前传感器档案完整快照 + 路径/补偿/曲线/速率；只读、不触发调零或写板。 EN: Frozen recording/CSV context: active geometry mapping + complete sensor profile snapshot + path/compensation/curve/rate; read-only, never tares or writes the board."
        ctx = {}
        try:
            geo = None
            try:
                geo = self._geometry_for_b(b, prefer_applied=True)
            except Exception:
                geo = None
            eff = geo.to_snapshot() if geo is not None else None
            if eff is not None:
                ctx["mapping"] = eff
            snap = None
            prov = getattr(self, "sensor_profile_recording_provider", None)
            if callable(prov):
                try:
                    got = prov(b) or {}
                    if isinstance(got, dict):
                        snap = got.get("sensor_profile")
                except Exception:
                    snap = None
            if not isinstance(snap, dict) or not snap:
                snap = getattr(b, "sensor_profile_snapshot", None)
            if isinstance(snap, dict) and snap:
                # P0: 冻结的档案/接线/几何必须与实际生效映射完全一致（覆盖旧快照/同尺寸乱序/恒等），录制与 CSV 元数据才可复现。
                snap = copy.deepcopy(snap)
                ref = copy.deepcopy(snap.get("wiring") if isinstance(snap.get("wiring"), dict) else {})
                applied = getattr(b, "wiring_map_applied", None) is not None
                ref["snapshot"] = copy.deepcopy(eff)
                ref["geometry"] = copy.deepcopy(eff) if eff is not None else {}
                ref["confirmed"] = True
                ref["coordinate_system"] = str(ref.get("coordinate_system") or "sensor")
                if eff is not None:
                    ref["source"] = "manual" if applied else str(ref.get("source") or "manual")
                    if eff.get("mapping_id"):
                        ref["preset_id"] = str(eff.get("mapping_id") or "")
                    if eff.get("mapping_version"):
                        ref["preset_version"] = eff.get("mapping_version")
                    if eff.get("name"):
                        ref["name"] = str(eff.get("name") or "")
                else:
                    ref["source"] = str(ref.get("source") or "default")
                snap["wiring"] = ref
                snap["geometry"] = copy.deepcopy(eff) if eff is not None else {}
                ctx["sensor_profile"] = snap
                for k in ("profile", "curve", "path", "compensation", "wiring", "zero_load",
                          "line_resistances", "derived", "semantics", "sensor_rows", "sensor_cols",
                          "resistance_basis", "coordinate_system"):
                    if k in snap:
                        ctx[k] = snap[k]
                prof = snap.get("profile") or {}
                if isinstance(prof, dict) and prof:
                    ctx["sensor"] = {
                        "id": prof.get("device_id"), "short_id": prof.get("short_code"),
                        "label": prof.get("name"), "rows": prof.get("rows"), "cols": prof.get("cols"),
                        "model": prof.get("model"), "batch": prof.get("batch"),
                        "profile_version": prof.get("profile_version"),
                    }
            if "wiring" not in ctx:
                if eff is not None:
                    ctx["wiring"] = {"source": "manual", "snapshot": eff, "geometry": eff,
                                     "confirmed": True, "coordinate_system": "sensor"}
            s = getattr(b, "session", None)
            if s is not None and getattr(s, "active", False):
                ctx["rate"] = {"requested_mhz": int(getattr(s, "mhz_req", 0) or 0),
                               "confirmed_mhz": int(getattr(s, "mhz_ack", 0) or 0),
                               "requested_hz": RC.format_mhz(int(getattr(s, "mhz_req", 0) or 0)),
                               "confirmed_hz": RC.format_mhz(int(getattr(s, "mhz_ack", 0) or 0)),
                               "single": bool(getattr(s, "single", False))}
        except Exception:
            pass
        return ctx

    def _csv_sensor_context_for_export(self, key=""):
        try:
            if self.csv_export_current_frame_error(key):
                return None
            b = self.engine.boards.get(key) if key else self._current_board()
            return self._sensor_context_for_recording(b) if b is not None else None
        except Exception:
            return None

    # ------------------------------------------------------------------ tutorial (11) locator
    def _tutorial_locator(self, host, target_id):
        "ZH: 教程定位：接线/划线目标按需打开对应窗口，其余目标交回教程默认定位（只切页/展开侧栏/滚动，不发命令、不改实验）。 EN: Tutorial locate: wiring/swipe targets open their windows on demand; all other targets delegate to the default tutorial locator (page/sidebar/scroll only; never commands or experiments)."
        try:
            from .tutorial import locate_target, TARGET_SELECTORS
            if target_id in ("wiring.panel", "wiring.batch", "wiring.preview", "wiring.apply", "wiring.unused"):
                if getattr(self, "_wiring_dialog", None) is None:
                    self._open_wiring_editor()
            elif target_id == "wiring.gesture":
                if getattr(self, "_wiring_dialog", None) is None:
                    self._open_wiring_editor()
                if getattr(self, "_gesture_dialog", None) is None:
                    self._open_gesture_wizard()
            return locate_target(host, target_id, TARGET_SELECTORS)
        except Exception as exc:
            return {"ok": False, "target": target_id, "error": type(exc).__name__ + ": " + str(exc)}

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
            old_path = self.recording.path
            recmod.export_point_csv(self.recording, r, c, p)
            self.rec_msg.setText(_tr("msg.cd98284b3471", _0=p))
            self._close_recording_handle()
            self.recording = recmod.Recording(old_path)

    def _export_matrix_dialog(self):
        if not self._export_guard():
            return
        p, _ = QFileDialog.getSaveFileName(self, _tr("msg.a66965d195b1"),
                                           str(Path.home() / f"matrix_frame{self.replay_index}.csv"), "CSV (*.csv)")
        if p:
            old_path = self.recording.path
            recmod.export_matrix_csv(self.recording, self.replay_index, p)
            self.rec_msg.setText(_tr("msg.4557ac7a1d6b", _0=p))
            self._close_recording_handle()
            self.recording = recmod.Recording(old_path)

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
                   PAGE_DIAG: "errors", PAGE_FW: "firmware", PAGE_HELP: "software", PAGE_BOARDS: "boards"}.get(p, "software")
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
        "ZH: 单击设备行的下（版本）行可打开其固件中心；活动栏实际尺寸变化后重排溢出。\n\nEN: Single click on the lower (version) line of a device row opens its firmware center; rail resize triggers a fresh overflow layout."
        try:
            # ZH: 应用级事件过滤器捕获 Ctrl 松开与窗口失焦，立即结束 Ctrl+Tab 循环。 EN: The application filter catches Ctrl release and window deactivation to end the Ctrl+Tab cycle immediately.
            if ev.type() == QEvent.KeyRelease and ev.key() == Qt.Key_Control:
                self._end_mru_cycle()
            elif ev.type() in (QEvent.WindowDeactivate, QEvent.ApplicationDeactivate):
                if obj is self or ev.type() == QEvent.ApplicationDeactivate:
                    self._end_mru_cycle()
            if hasattr(self, "rail") and obj is self.rail and ev.type() == QEvent.Resize:
                if not getattr(self, "_rail_resize_pending", False):
                    self._rail_resize_pending = True
                    QTimer.singleShot(0, self._run_deferred_rail_arrange)
                return super().eventFilter(obj, ev)
            # ZH: 溢出按钮聚焦时 Enter/Return/Down 直接打开被收起菜单；Space 由 QToolButton 原生处理。
            # EN: Enter/Return/Down on the focused overflow button opens the collapsed menu directly; Space stays native to QToolButton.
            ext = getattr(self, "_menu_ext_button", None)
            if ext is not None and obj is ext and ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Down):
                if ext.isEnabled() and ext.isVisible():
                    menu = ext.menu()
                    if menu is not None:
                        menu.popup(ext.mapToGlobal(ext.rect().bottomLeft()))
                return True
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

    # ------------------------------------------------------------------ workbench commands/menus | ZH: ------------------------------------------------------------------ 工作台命令/菜单
    def _show_gear_menu(self):
        "ZH: 左下设置齿轮展开同源菜单：首选项、颜色主题、语言、检查软件更新（不迁移主题按钮）。 EN: Bottom-left gear opens the shared menu: Preferences, Color Theme, Language, Check for Updates (no migrated theme button)."
        menu = WB.build_gear_menu(self)
        self._gear_menu = menu
        menu.exec(self.rail_settings.mapToGlobal(self.rail_settings.rect().bottomLeft()))
        menu.deleteLater()

    def _open_preferences(self):
        "ZH: 首选项窗口：语言即时切换、颜色主题与软件更新设置入口共用同一流程。 EN: Preferences dialog: immediate language switch, Color Theme and Software Update Settings share the existing flows."
        dlg = WB.PreferencesDialog(self)
        dlg.exec()
        theme_req = bool(getattr(dlg, "theme_requested", False))
        upd_req = bool(getattr(dlg, "updates_requested", False))
        dlg.deleteLater()
        if theme_req:
            self._open_theme_picker()
        if upd_req:
            self._open_software_updates()

    def _show_about(self):
        "ZH: 关于对话框显示版本与协议；不访问设备或网络。 EN: About dialog shows version and protocol; no device or network access."
        msg = _tr("ui.about.text", _0=APP_VERSION, _1=PROTOCOL_VERSION)
        try:
            QMessageBox.about(self, _tr("ui.menu.help.about").replace("…", ""), msg)
        except Exception:
            self._log("INFO", _tr("ui.menu.help.about"), msg)

    def _wb_goto(self, name):
        if name in VIEW_PAGE:
            self._set_page(VIEW_PAGE[name])
        return False

    def _wb_has_board(self):
        return self._current_board() is not None

    def _wb_open_firmware(self):
        b = self._current_board()
        if b is not None:
            self._fw_for_board(b)
        else:
            self._set_page(PAGE_FW)

    def _wb_open_manual(self):
        "ZH: 打开帮助页中的使用手册入口（本地离线帮助）。 EN: Open the user manual entry in the local offline Help page."
        self._load_help_index()
        self._set_page(PAGE_HELP)
        try:
            self.help_search.setText("")
            self.help_list.setCurrentRow(0)
            if self.help_list.currentItem() is not None:
                self._help_selected(self.help_list.currentItem())
        except Exception:
            pass

    def _wb_go_guard(self):
        try:
            n = len(self._workspace_model.open_ids)
        except Exception:
            n = 0
        return (n > 1, "" if n > 1 else _tr("ui.wb.reason.single_view"))

    def _wb_locate_point(self):
        "ZH: 跳到热图并聚焦当前测点；不改采集/会话/数据。 EN: Go to the heat map and focus the selected point; capture/session/data stay untouched."
        self._set_page(PAGE_HEAT)
        try:
            self.heat.setFocus()
            self.heat.update()
        except Exception:
            pass
        return True

    def _wb_timeline_guard(self):
        tl = getattr(self, "timeline", None)
        if self.recording is not None or self.demo is not None or (tl is not None and tl.task_active()):
            return True, ""
        b = self._current_board()
        s = getattr(b, "session", None) if b is not None else None
        if b is not None and s is not None and (getattr(s, "active", False) or getattr(b, "state", "") in ("stopping", "stop_unconfirmed")):
            return True, ""
        return False, _tr("ui.wb.reason.no_timeline")

    def _wb_toggle_timeline(self):
        ok, _why = self._wb_timeline_guard()
        if not ok:
            return
        cur = bool(getattr(self, "timeline", None) and self.timeline.isVisible())
        self._timeline_override = not cur
        try:
            self.timeline.refresh_state()
        except Exception:
            pass
        self._arrange()

    def _wb_inspector_checked(self):
        return bool(getattr(self, "hm_inspect_scroll", None) is not None and self.hm_inspect_scroll.isVisible())

    def _wb_toggle_inspector(self):
        self._inspect_override = not self._wb_inspector_checked()
        self._arrange()

    def _wb_export_guard(self, kind):
        if self.recording is not None:
            return True, ""
        return False, _tr("ui.menu.file.reason.no_record")

    def _text_edit_focus(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser)):
            return fw
        return None

    def _wb_edit_guard(self, kind):
        "ZH: 编辑菜单按当前焦点提供撤销/重做/剪切/复制/粘贴/全选；热图仅提供复制测点值；其余明确禁用。 EN: Edit menu offers undo/redo/cut/copy/paste/select-all for the focused text widget; the heat map offers Copy Point Value; everything else is disabled with a reason."
        if kind == "copy_heat":
            if self.heat is not None and self.heat.codes is not None:
                return True, ""
            return False, _tr("ui.wb.reason.no_heat")
        fw = self._text_edit_focus()
        if fw is None:
            return False, _tr("ui.menu.edit.reason.no_text")
        if isinstance(fw, QLineEdit):
            editable = not fw.isReadOnly()
            has_sel = bool(fw.hasSelectedText())
            has_text = bool(fw.text())
            undo_ok = bool(fw.isUndoAvailable()) if hasattr(fw, "isUndoAvailable") else True
            redo_ok = bool(fw.isRedoAvailable()) if hasattr(fw, "isRedoAvailable") else True
        else:
            editable = not fw.isReadOnly()
            cur = fw.textCursor()
            has_sel = bool(cur.hasSelection())
            has_text = bool(fw.toPlainText())
            doc = fw.document()
            undo_ok = bool(doc.isUndoAvailable())
            redo_ok = bool(doc.isRedoAvailable())
        if kind in ("undo",):
            return (undo_ok and editable, _tr("ui.menu.edit.reason.no_undo") if not undo_ok else _tr("ui.menu.edit.reason.readonly"))
        if kind in ("redo",):
            return (redo_ok and editable, _tr("ui.menu.edit.reason.no_redo") if not redo_ok else _tr("ui.menu.edit.reason.readonly"))
        if kind in ("cut",):
            if not editable: return False, _tr("ui.menu.edit.reason.readonly")
            return (has_sel, "" if has_sel else _tr("ui.menu.edit.reason.no_selection"))
        if kind == "copy":
            return (has_sel, "" if has_sel else _tr("ui.menu.edit.reason.no_selection"))
        if kind == "paste":
            if not editable: return False, _tr("ui.menu.edit.reason.readonly")
            return True, ""
        if kind == "select_all":
            return (has_text, "" if has_text else _tr("ui.menu.edit.reason.no_selection"))
        return False, _tr("ui.menu.edit.reason.no_text")

    def _wb_edit(self, kind):
        if kind == "copy_heat":
            self._wb_copy_heat()
            return
        fw = self._text_edit_focus()
        if fw is None:
            return
        try:
            if kind == "undo": fw.undo()
            elif kind == "redo": fw.redo()
            elif kind == "cut": fw.cut()
            elif kind == "copy": fw.copy()
            elif kind == "paste": fw.paste()
            elif kind == "select_all": fw.selectAll()
        except Exception:
            pass

    def _wb_copy_heat(self):
        "ZH: 复制当前热图测点的坐标、原码、阻值与质量；不修改测点或数据。 EN: Copy the selected heat-map point coordinates, raw code, resistance and quality; selection/data stay untouched."
        try:
            if self.heat.codes is None:
                return False
            r, c = int(self.heat.sel_r), int(self.heat.sel_c)
            code = int(self.heat.codes[r, c])
            ohm = float(r16.R16_LUT[code])
            quality = r16.quality_of(code)
            text = "R%02d C%02d\tcode=%d\t%s\t%s" % (r + 1, c + 1, code, r16.format_ohm(ohm) if code <= r16.MAX_CODE else "—", quality)
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(text)
            self._log("INFO", _tr("ui.menu.edit.copy_heat"), text)
            return True
        except Exception:
            return False

    def _wb_start_guard(self, kind):
        if self._exit_new_work_locked():
            return False, _tr("ui.wb.reason.locked")
        b = self._current_board()
        if b is None:
            return False, _tr("ui.menu.device.reason.no_board")
        if self.recording is not None or self.demo is not None:
            return False, _tr("ui.wb.reason.replay")
        if kind == "real" and getattr(b, "source", "") == "sim":
            return False, _tr("ui.wb.reason.not_real")
        if kind == "sim" and getattr(b, "source", "") != "sim":
            return False, _tr("ui.wb.reason.not_sim")
        if b.state in ("capturing", "waiting_first", "starting"):
            return False, _tr("ui.wb.reason.busy")
        if b.state in ("stopping", "stop_unconfirmed"):
            return False, _tr("ui.wb.reason.stopping")
        if b.info is None:
            return False, _tr("ui.wb.reason.await_info")
        if not getattr(b, "controllable", False) or b.readonly_reason or b.conflict:
            why = b.readonly_reason or b.conflict or self._component_reason_text(self._component_reason_code(self._resolve_device(b)))
            return False, _tr("ui.wb.reason.readonly") + ((": " + why) if why else "")
        return True, ""

    def _wb_start_capture(self, kind):
        ok, why = self._wb_start_guard(kind)
        if not ok:
            self._log("WARN", _tr("ui.menu.device.start" if kind == "real" else "ui.menu.sim.start"), why)
            return
        self._main_action()

    def _wb_stop_guard(self, kind):
        if self._install_exit_in_progress:
            return False, _tr("ui.wb.reason.locked")
        b = self._current_board()
        if b is None:
            return False, _tr("ui.menu.device.reason.no_board")
        if kind == "sim" and getattr(b, "source", "") != "sim":
            return False, _tr("ui.wb.reason.not_sim")
        if kind == "real" and getattr(b, "source", "") == "sim":
            return False, _tr("ui.wb.reason.not_real")
        if b.state in ("capturing", "waiting_first", "starting"):
            return True, ""
        if b.state in ("stopping", "stop_unconfirmed"):
            return False, _tr("ui.wb.reason.stopping")
        return False, _tr("ui.menu.device.reason.not_capturing")

    def _wb_stop_selected(self, kind):
        ok, why = self._wb_stop_guard(kind)
        if not ok:
            self._log("WARN", _tr("ui.capture.stop_all"), why)
            return False
        b = self._current_board()
        if b is None:
            return False
        try:
            ok2, msg = self.engine.stop_capture(b.key)
            if not ok2 and msg:
                self._log("WARN", _tr("ui.capture.stop_all"), msg)
            self.refresh()
            return bool(ok2)
        except Exception as exc:
            self._log("ERROR", _tr("ui.capture.stop_all"), str(exc))
            return False

    def _wb_stop_all_guard(self):
        if self._install_exit_in_progress:
            return False, _tr("ui.wb.reason.locked")
        snap = self._stop_all_snapshot()
        if snap["actionable"]:
            return True, ""
        return False, _tr("ui.capture.stop_all_none")

    def _wb_record_guard(self):
        if self._exit_new_work_locked():
            return False, _tr("ui.wb.reason.locked")
        b = self._current_board()
        if b is None:
            return False, _tr("ui.menu.device.reason.no_board")
        if b.recorder is not None:
            return True, ""
        if self.recording is not None or self.demo is not None:
            return False, _tr("ui.controls.record.disabled.replay")
        if b.session is not None and b.session.active:
            return True, ""
        return False, _tr("ui.controls.record.disabled.no_session")

    def _wb_record_label(self):
        b = self._current_board()
        return _tr("msg.9aa72a2a599b") if (b is not None and b.recorder is not None) else _tr("msg.9058a1c2c59e")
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
        # ZH: 状态栏仅显示一个更新入口：有后台任务项时隐藏常驻更新 chip，任务结束后恢复。 EN: Only one update entry in the status bar: hide the permanent chip while the task item is active and restore it afterwards.
        if self._update_task_active():
            if not self.sb_update.isHidden():
                self.sb_update.setVisible(False)
        elif self.sb_update.isHidden() and not getattr(self, "_closed", False):
            self.sb_update.setVisible(True)

    def _mount_update_task_item(self):
        "ZH: 把协调器的后台任务项挂到状态栏现有更新入口旁（同一槽位二选一），不重建任务。 EN: Embed the coordinator's background task item beside the existing status-bar update entry (one of the two visible at a time) without rebuilding the task."
        bg = getattr(self, "update_background", None)
        if bg is None or not hasattr(self, "statusbar") or not hasattr(self, "sb_update"):
            return
        try:
            strip = bg.strip()
            lay = self.statusbar.layout()
            idx = lay.indexOf(self.sb_update) if lay is not None else -1
            slot = strip.attach_to_layout(lay, idx + 1 if idx >= 0 else 1)
            self.sb_update_task = slot
            self._update_task_strip = strip
            strip.apply_density(self.width())
            strip.hide()
            if not self.sb_update.isVisible():
                self.sb_update.setVisible(True)
        except Exception as exc:
            try:
                self._log("WARN", _tr("ui.update.title"), "mount task item: " + type(exc).__name__ + ": " + str(exc))
            except Exception:
                pass

    def _update_task_active(self) -> bool:
        "ZH: 是否存在活动的状态栏后台任务（以逻辑 active 为准，窗口未显示时也不误判）。 EN: Whether a background task is logically active (not merely visible), even before the window is shown."
        strip = getattr(self, "_update_task_strip", None)
        if strip is None:
            bg = getattr(self, "update_background", None)
            strip = bg.strip() if bg is not None and hasattr(bg, "strip") else None
        try:
            return bool(strip is not None and strip.is_active())
        except Exception:
            return False

    def _set_update_task_active(self, active: bool):
        "ZH: 协调器任务项显示/隐藏时保持状态栏仅一处更新入口，并重排密度与次要条目。 EN: Keep exactly one update entry when the coordinator task item shows/hides, then refit density and secondary items."
        if not hasattr(self, "sb_update"):
            return
        try:
            if active:
                if self.sb_update.isVisible():
                    self.sb_update.setVisible(False)
            else:
                self._refresh_software_chip()
                if not getattr(self, "_closed", False):
                    self.sb_update.setVisible(True)
            self._arrange_status_items()
        except Exception:
            pass

    def _software_auto_check(self):
        if self._closed or self._software_auto_checked:
            return
        self._software_auto_checked = True
        policy = getattr(self, "update_policy", None)
        if policy is not None:
            try:
                boot = getattr(self, "_update_boot", None)
                if boot is not None and getattr(boot, "suppress_auto_network", False):
                    return
                decision = policy.claim_startup_check()
                if not (getattr(decision, "allowed", False) and getattr(decision, "should_check", False)):
                    return
            except Exception:
                return
        accepted = False
        try:
            # ZH: GUI 正常冷启动显式标记 startup：每次启动检查一次，不受上次启动 24h 冷却抑制；未授权/无源/无信任仍由服务门禁拦截，同进程并发合并保持不变。
            # EN: Normal GUI cold start passes startup explicitly: each launch checks once regardless of the previous launch's 24h throttle; consent/source/trust gates still apply and in-process coalescing stays intact.
            accepted = self.software.check_async(manual=False, startup=True)
        except TypeError:
            # ZH: 兼容尚未提供 startup 参数的服务替身；正式服务始终支持 startup。
            # EN: Compatibility with service doubles lacking startup; the real service always supports it.
            try:
                accepted = self.software.check_async(manual=False)
            except Exception:
                accepted = False
        except Exception:
            accepted = False
        # ZH: 通知后台协调器这次启动检查（最多生效一次）；检查完成后若策略为 download_ask 且已授权/空闲，将自动后台下载并在底栏非打断提示。
        # EN: Tell the background coordinator about this startup check (at most once); once it completes, under download_ask + authorized/idle it auto-downloads in the background and shows a non-interrupting strip.
        try:
            bg = getattr(self, "update_background", None)
            if bg is not None:
                bg.note_startup_check_started(accepted=accepted)
        except Exception:
            pass

    def _open_software_updates(self):
        "ZH: 唯一的软件更新入口流程；对话已打开时复用并激活，不创建第二个窗口。\n\nEN: The single software-update entry flow; reuse and raise the open dialog instead of creating a second window."
        if self._exit_new_work_locked():
            return None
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
        install_plan = None
        try:
            dlg.exec()
            if getattr(dlg, "install_action", False) and getattr(dlg, "verified_plan", None):
                install_plan = dlg.verified_plan
        finally:
            self._software_dialog = None
            dlg.deleteLater()
        if not install_plan:
            self._pending_update_exit = None
        self._refresh_software_chip()
        self._disc_sig = None
        try:
            self._refresh_extensions()
        except Exception:
            pass
        self.refresh()
        if install_plan:
            self._begin_install_exit(install_plan)
        return dlg

    # ------------------------------------------------------------------ update install handoff | ZH: ------------------------------------------------------------------ 更新安装交接
    def _exit_active_entries(self):
        "ZH: 列出当前会阻止退出安装的采集/录制板卡；用于确认文案、目标快照与停止范围。 EN: List boards currently blocking exit-and-install; used for confirmation copy, target snapshot and stop scope."
        out = []
        for board in list(self.engine.boards.values()):
            rec = board.recorder is not None
            if board.state in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed") or rec:
                out.append({"key": board.key, "name": self.engine.board_display(board),
                            "state": board.state, "recording": bool(rec),
                            "sid": int(getattr(getattr(board, "session", None), "sid", 0) or 0),
                            "board_id": id(board), "boot": getattr(board, "boot", None)})
        return out

    @staticmethod
    def _exit_session_key(s):
        "ZH: 会话身份（对象、SID、启动/端口代次、启动时间）；不包含帧数等会随采集变化的值。 EN: Session identity (object, SID, boot/port generation, start time) excluding values that change during capture such as frame counts."
        if s is None:
            return None
        return {"id": id(s), "sid": int(getattr(s, "sid", 0) or 0),
                "boot": getattr(s, "boot", None), "owner_port": getattr(s, "owner_port", None),
                "owner_generation": getattr(s, "owner_generation", None),
                "started_at": getattr(s, "started_at", None),
                "started_wall": getattr(s, "started_wall", None),
                "active": bool(getattr(s, "active", False))}

    @staticmethod
    def _exit_recorder_key(b):
        "ZH: 录制身份（写入器对象与其目录）；更换录制器或目录都视为录制更换。 EN: Recording identity (writer object and its directory); replacing either counts as a recording change."
        rw = getattr(b, "recorder", None)
        if rw is None:
            return None
        return {"id": id(rw), "dir": str(getattr(rw, "dir", getattr(b, "recording_dir", "")) or "")}

    def _exit_target_snapshot(self):
        "ZH: 冻结全部在线板卡的身份、连接代次、启动标识、会话、录制与录制目录；用于确认前冻结及停止/保存期间复核。 EN: Freeze every online board identity, connection generations, boot, session, recording and recording dir for pre-confirmation freezing and stop/save rechecks."
        snap = {}
        for key, b in list(self.engine.boards.items()):
            ports = {}
            try:
                port_items = sorted((getattr(b, "ports", {}) or {}).items(), key=lambda kv: str(kv[0]))
            except Exception:
                port_items = []
            for role, pid in port_items:
                p = self.engine.ports.get(pid)
                ports[str(role)] = {"pid": pid, "generation": getattr(p, "generation", None),
                                    "closed": bool(getattr(p, "closed", False))}
            snap[key] = {"id": id(b), "uid": getattr(b, "uid_hex", None),
                         "source": getattr(b, "source", None), "boot": getattr(b, "boot", None),
                         "model": getattr(b, "model", None), "ports": ports,
                         "session": self._exit_session_key(getattr(b, "session", None)),
                         "recorder": self._exit_recorder_key(b),
                         "recording_dir": str(getattr(b, "recording_dir", "") or "")}
        return snap

    def _exit_targets_valid(self, frozen, phase="pre"):
        "ZH: 校验冻结目标。pre：板卡集合/连接代次/启动标识/会话/录制必须与确认时完全一致；stopping/post：允许原会话停止、原录制关闭，但禁止重连、新板、新会话、新录制或录制器更换。 EN: Validate frozen targets. pre: board set/connection generations/boot/session/recording must exactly match confirmation; stopping/post: original sessions may stop and original recordings close, but reconnect, new boards, new sessions, new recordings or recorder replacement are refused."
        try:
            old = (frozen or {}).get("snapshot") or {}
            cur = self._exit_target_snapshot()
        except Exception as exc:
            return False, "snapshot failed: " + str(exc)
        if set(cur) != set(old):
            added = sorted(str(x) for x in (set(cur) - set(old)))
            removed = sorted(str(x) for x in (set(old) - set(cur)))
            return False, "board set changed (added=%s removed=%s)" % (added, removed)
        for key in old:
            o = old[key]; n = cur[key]
            for field in ("id", "uid", "source", "boot", "model", "ports"):
                if n.get(field) != o.get(field):
                    return False, "%s %s changed" % (key, field)
            osess = o.get("session"); nsess = n.get("session")
            if phase == "pre":
                if nsess != osess:
                    return False, "%s session/active state changed" % key
                if n.get("recorder") != o.get("recorder"):
                    return False, "%s recording changed" % key
                if o.get("recorder") is not None and n.get("recording_dir") != o.get("recording_dir"):
                    return False, "%s recording path changed" % key
            else:
                if osess is None:
                    if nsess is not None:
                        return False, "%s new session started" % key
                else:
                    if nsess is None:
                        return False, "%s session vanished" % key
                    for field in ("id", "sid", "boot", "owner_port", "owner_generation", "started_at", "started_wall"):
                        if nsess.get(field) != osess.get(field):
                            return False, "%s session changed (%s)" % (key, field)
                orec = o.get("recorder"); nrec = n.get("recorder")
                if orec is None:
                    if nrec is not None:
                        return False, "%s new recording started" % key
                elif nrec is not None and nrec != orec:
                    return False, "%s recording replaced" % key
        return True, ""

    def _freeze_exit_targets(self):
        "ZH: 在弹确认框或开始退出前冻结目标、活动条目与录制写入器；后续所有 STOP、保存与提交都只针对此快照。 EN: Freeze targets, active entries and recorder writers before a confirmation dialog or exit; all later STOPs, saving and commits are checked against this snapshot."
        snap = self._exit_target_snapshot()
        entries = self._exit_active_entries()
        recs = {}
        for key, b in list(self.engine.boards.items()):
            rw = getattr(b, "recorder", None)
            if rw is not None:
                recs[key] = rw
        return {"snapshot": snap, "entries": entries, "recorders": recs}

    def _firmware_busy(self):
        "ZH: 检查实际固件任务与下载/准备/校验/写入/安装各阶段；同时检查 download_state、任务/阶段属性、线程/任务对象与忙标志。 EN: Check actual firmware tasks and download/prepare/verify/write/install stages via download_state, task/stage attributes, thread/task objects and busy flags."
        fw = getattr(self, "fw", None)
        if fw is None:
            return False, ""
        busy_states = {"downloading", "connecting", "preparing", "verifying", "writing", "installing",
                       "erasing", "flashing", "programming", "committing", "rebooting", "updating",
                       "starting", "busy", "active", "in_progress", "in-progress"}
        def state_busy(value):
            if not isinstance(value, str):
                return False
            return value.strip().lower().replace(" ", "_") in busy_states
        def obj_active(obj):
            if obj is None or obj is False:
                return False
            if obj is True:
                return True
            if state_busy(obj):
                return True
            for name in ("is_alive", "isRunning", "isActive"):
                fn = getattr(obj, name, None)
                if callable(fn):
                    try:
                        if fn():
                            return True
                    except Exception:
                        pass
            for name in ("running", "busy", "active"):
                try:
                    if getattr(obj, name, False) is True:
                        return True
                except Exception:
                    pass
            for name in ("state", "phase", "stage", "status"):
                try:
                    if state_busy(getattr(obj, name, None)):
                        return True
                except Exception:
                    pass
            return False
        def dict_busy(rec, where):
            if isinstance(rec, dict):
                for k in ("state", "phase", "stage", "status"):
                    if state_busy(rec.get(k)):
                        return where + "=" + str(rec.get(k))
                for k in ("task", "thread", "worker", "job", "handle"):
                    if obj_active(rec.get(k)):
                        return where + "." + k
            elif state_busy(rec):
                return where + "=" + str(rec)
            elif obj_active(rec):
                return where
            return ""
        ds = getattr(fw, "download_state", None)
        if isinstance(ds, dict):
            for ver, rec in list(ds.items()):
                detail = dict_busy(rec, "download_state[%s]" % ver)
                if detail:
                    return True, detail
        for attr in ("download_state", "install_state", "write_state", "task_state", "update_state",
                     "firmware_state", "state", "phase", "stage", "status"):
            try:
                val = getattr(fw, attr, None)
            except Exception:
                continue
            if attr == "download_state" and isinstance(val, dict):
                continue
            detail = dict_busy(val, attr)
            if detail:
                return True, detail
        for attr in ("busy", "is_busy", "downloading", "writing", "installing", "preparing", "verifying"):
            try:
                val = getattr(fw, attr, None)
            except Exception:
                continue
            if val is True:
                return True, attr
            if callable(val):
                try:
                    if val() is True:
                        return True, attr + "()"
                except Exception:
                    pass
        for attr in ("active_task", "current_task", "install_task", "write_task", "firmware_task", "task",
                     "task_obj", "_task", "_thread", "_download_thread", "_install_thread", "_write_thread",
                     "worker", "_worker"):
            try:
                obj = getattr(fw, attr, None)
            except Exception:
                continue
            if obj_active(obj):
                return True, attr
        return False, ""

    @staticmethod
    def _recorder_finished(rw):
        "ZH: 录制写入器是否已完全收尾（线程结束、清单完成、文件关闭）；用于等待真实落盘。 EN: Whether a recorder has fully finished (writer thread ended, manifest complete, files closed); used to wait for real flushing."
        try:
            th = getattr(rw, "_thread", None)
            if th is not None and hasattr(th, "is_alive") and th.is_alive():
                return False
            man = getattr(rw, "manifest", None)
            if isinstance(man, dict) and man.get("status") not in (None, "complete"):
                return False
            if hasattr(rw, "closed") and not getattr(rw, "closed", False):
                return False
        except Exception:
            return False
        return True

    def _exit_new_work_locked(self):
        "ZH: 确认/等待/交接期间禁止开始新的采集、录制、设备/模拟板或固件下载等冲突操作；停止与已开始的后台记录不被新入口启动。 EN: Block new conflicting capture/recording/device-or-simulator/firmware-download actions while confirming, waiting or handing off; stopping existing work is not started by new entries."
        return bool(self._install_exit_in_progress or self._update_close_prompting or
                    getattr(self, "_install_confirm_prompting", False) or
                    getattr(self, "_pending_update_exit", None) is not None)


    def _handoff_module(self):
        "ZH: 延迟载入安装交接模块；缺少时返回 None 而不执行任何安装动作。 EN: Lazily load the install handoff module; return None without any install action when unavailable."
        try:
            from .. import update_handoff as mod
            return mod
        except Exception:
            return None

    def _verify_update_plan(self, plan):
        "ZH: 安装前复核；优先使用已载入交接层的校验函数，缺失时明确失败而不是放行。 EN: Pre-install re-verification; use the handoff layer validator and fail closed when unavailable."
        try:
            from .. import update_handoff as uh
        except Exception as exc:
            raise RuntimeError("install handoff verification unavailable: " + str(exc)) from exc
        if hasattr(uh, "verify_install_plan"):
            return uh.verify_install_plan(self.software, plan)
        fn = getattr(uh, "build_install_plan", None)
        if fn is None:
            raise RuntimeError("install handoff verification unavailable")
        path = plan.get("installer_path") or plan.get("path") or ""
        cache_dir = plan.get("cache_dir") or (Path(self._cache_root) / "software_downloads")
        fresh = fn(self.software, path, cache_dir=cache_dir)
        if not fresh.get("identity") or str(fresh.get("identity")) != str(plan.get("identity", "")):
            raise ValueError("install plan identity changed")
        return fresh

    def _launch_update_handoff(self, plan):
        "ZH: 调用独立启动器（等待原 PID 退出后再交互启动安装器）；测试可替换此方法。 EN: Call the independent launcher (waits for this PID to exit, then starts the installer interactively); tests may replace this method."
        try:
            from .. import update_launcher as ul
        except Exception as exc:
            raise RuntimeError("update launcher unavailable: " + str(exc)) from exc
        fn = getattr(ul, "launch_update_handoff", None)
        if fn is None:
            raise RuntimeError("update launcher entry unavailable")
        cache_dir = plan.get("cache_dir") or (Path(self._cache_root) / "software_downloads")
        kwargs = {"pid": os.getpid(), "cache_dir": cache_dir}
        try:
            params = inspect.signature(fn).parameters
            if "wait_tick" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                kwargs["wait_tick"] = self._handoff_wait_tick
            if "defer_confirmation" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                kwargs["defer_confirmation"] = True
        except Exception:
            pass
        try:
            info = fn(plan, **kwargs)
        except TypeError:
            info = fn(plan, os.getpid(), self._cache_root)
        if isinstance(info, dict):
            if info.get("ok") is False:
                raise RuntimeError(str(info.get("error") or "launcher failed"))
            return info
        return {"ok": True, "result": info}

    def _handoff_wait_tick(self):
        "ZH: 并发交接有界等待期间处理挂起的 Qt 事件，保持重绘与定时器响应；_install_exit_in_progress 与更新锁阻止重入退出或新操作。 EN: Process pending Qt events while a bounded concurrent-handoff wait is in progress so repaint and timers stay responsive; _install_exit_in_progress and the update lock prevent re-entrant exit or new work."
        try:
            app = QApplication.instance()
            if app is not None:
                app.processEvents()
        except Exception:
            pass

    @staticmethod
    def _handoff_outcome(info):
        "ZH: 统一解释启动器结果，作为所有退出入口唯一判据：仅确认 started 且没有 exit_allowed=False/未确认标记才允许退出一次；reused 只可绑定进度；preparing 表示同计划仍在准备；confirming 表示本窗口已启动监视器但尚未收到可信就绪；previous_failed/cancelled/failed 为明确失败。缺失、未确认或矛盾返回绝不当作 started。 EN: Single interpretation of every launcher result and the only exit criterion: only started without exit_allowed=False or unconfirmed markers may exit once; reused only binds progress; preparing means same-plan preparation; confirming means this window spawned a monitor but has not received trusted readiness; previous_failed/cancelled/failed are explicit failures. Missing/unconfirmed/contradictory results are never treated as started."
        if not isinstance(info, dict) or info.get("ok") is False:
            return "failed"
        outcome = str(info.get("outcome") or "").strip().lower()
        known = ("started", "reused", "preparing", "confirming", "previous_failed", "cancelled", "failed")
        non_start = ("reused", "preparing", "confirming", "previous_failed", "cancelled", "failed")
        if outcome not in known:
            outcome = ""
        exit_allowed = info.get("exit_allowed")
        pending_flag = bool(info.get("pending_confirmation") is True or info.get("confirmation_pending") is True)
        started_false = bool("started" in info and info.get("started") is False)
        started_true = bool(info.get("started") is True)
        # Priority: explicit refusal or unconfirmed markers always beat started/outcome.
        if exit_allowed is False or started_false or pending_flag:
            if outcome in non_start:
                return outcome
            if info.get("preparing") is True:
                return "preparing"
            if pending_flag:
                return "confirming"
            if info.get("reused") is True or info.get("duplicate") is True:
                return "reused" if info.get("already_started") is True else "preparing"
            if outcome == "started" or started_true:
                return "preparing"
            if started_false and outcome == "" and not pending_flag:
                return "preparing"
            return "failed"
        if outcome in known:
            return outcome
        if info.get("preparing") is True:
            return "preparing"
        if info.get("reused") is True or info.get("duplicate") is True:
            return "reused" if info.get("already_started") is True else "preparing"
        if started_true:
            return "started"
        if "started" in info:
            return "preparing"
        return "failed"

    @staticmethod
    def _is_handoff_conflict_error(exc):
        "ZH: 仅真正的交接冲突/判断不明进入“重新检测/查看详情”流程；前次失败等明确失败直接提示且不循环。 EN: Only genuine handoff conflicts/uncertainty enter Re-check/Details; explicit failures such as a previous failed attempt are shown directly without looping."
        code = str(getattr(exc, "code", "") or "")
        return code in ("handoff_in_progress", "handoff_uncertain", "handoff_foreign",
                        "handoff_access_denied", "handoff_archive_failed",
                        "handoff_mutex_unavailable", "handoff_archive_unsafe")

    def _handoff_outcome_message(self, outcome, info=None):
        "ZH: 把统一结果分类映射为当前语言的简短非退出说明；不含底层英文异常。 EN: Map the unified outcome to a concise localised non-exit message without raw English exception text."
        if outcome == "reused":
            return _tr("ui.update.handoff.reused")
        if outcome == "preparing":
            return _tr("ui.update.handoff.preparing")
        if outcome in ("confirming", "confirming_slow"):
            return _tr("ui.update.handoff.confirming_slow" if outcome == "confirming_slow" else "ui.update.handoff.confirming")
        if outcome == "withdrawing":
            return _tr("ui.update.handoff.withdrawing")
        if outcome == "withdrawing_slow":
            return _tr("ui.update.handoff.withdrawing_slow")
        if outcome in ("cancelled_notice", "cancelled"):
            return _tr("ui.update.handoff.cancelled_notice")
        if outcome == "previous_failed":
            return _tr("ui.update.handoff.previous_failed")
        if outcome == "started":
            return ""
        code = ""
        if isinstance(info, dict):
            code = str(info.get("code") or "")
        return _tr("ui.update.handoff.failed", _0=code or "launcher_failed")

    def _handoff_outcome_detail(self, outcome, info=None, *, slow=False, reason=""):
        "ZH: 非阻塞状态栏详情的简短说明；只包含可操作信息，不拼接原始英文异常。 EN: Concise details for the non-blocking status-bar details; actionable only, never raw English exceptions."
        if outcome == "reused":
            return _tr("ui.update.handoff.reused_detail")
        if outcome == "preparing":
            return _tr("ui.update.handoff.preparing_detail")
        if outcome in ("confirming", "confirming_slow"):
            detail = _tr("ui.update.handoff.confirming_slow_detail" if (slow or outcome == "confirming_slow") else "ui.update.handoff.confirming_detail")
            if reason:
                detail += "\n" + _tr("ui.update.handoff.confirming_reason", _0=str(reason))
            return detail
        if outcome in ("withdrawing", "withdrawing_slow"):
            detail = _tr("ui.update.handoff.withdrawing_slow_detail" if (slow or outcome == "withdrawing_slow") else "ui.update.handoff.withdrawing_detail")
            if reason:
                detail += "\n" + _tr("ui.update.handoff.confirming_reason", _0=str(reason))
            return detail
        if outcome in ("cancelled_notice", "cancelled"):
            return _tr("ui.update.handoff.cancelled_detail")
        return ""

    def _present_handoff_notice(self, state, notice, *, detail="", plan=None, slow=False):
        "ZH: 使用既有底部状态栏任务项/更新详情展示普通复用、准备、待确认或取消提示；非模态、不抢焦点、不遮挡。 EN: Present ordinary reuse/preparing/pending/cancel notices through the existing bottom status-bar task item/details; non-modal, no focus steal, no overlay."
        try:
            bg = getattr(self, "update_background", None)
            if bg is not None and hasattr(bg, "show_handoff_notice"):
                bg.show_handoff_notice(state, notice, detail=detail, plan=plan, slow=slow)
                return True
            if hasattr(self, "sb_update"):
                try:
                    self.sb_update.setText(str(notice or "")[:64])
                    self.sb_update.setToolTip("\n".join(x for x in (str(notice or ""), str(detail or "")) if x))
                except Exception:
                    pass
            return False
        except Exception:
            return False

    def _clear_handoff_notice(self, *, render=True):
        try:
            bg = getattr(self, "update_background", None)
            if bg is not None and hasattr(bg, "clear_handoff_notice"):
                bg.clear_handoff_notice(render=render)
        except Exception:
            pass

    def _show_install_error(self, message: str):
        "ZH: 显示安装交接失败原因（日志 + 可见消息框）；测试可替换以记录而不弹模态框。 EN: Show install handoff failure (log + visible message box); tests may replace it to record without a modal."
        try:
            self._log("ERROR", _tr("ui.update.title"), message)
        except Exception:
            pass
        try:
            QMessageBox.warning(self, _tr("ui.update.title"), message)
        except Exception:
            pass

    def _update_handoff_inspection(self, plan, exc=None):
        "ZH: 取得交接受阻证据（优先异常附带的只读检查）；仅只读，不清理任何文件。 EN: Get handoff block evidence (prefer read-only inspection attached to the exception); never cleans files."
        insp = getattr(exc, "inspection", None) if exc is not None else None
        if isinstance(insp, dict) and insp:
            return insp
        try:
            from .. import update_launcher as ul
            cache_dir = plan.get("cache_dir") or (Path(self._cache_root) / "software_downloads")
            return ul.inspect_handoff(cache_dir=cache_dir, plan=plan, timeout=45.0)
        except Exception as e:
            return {"schema": 1, "state": "uncertain", "active": True, "reclaimable": False,
                    "code": "handoff_inspect_failed", "detail": type(e).__name__ + ": " + str(e)}

    def _handoff_localized_message(self, exc, inspection=None):
        "ZH: 把交接状态映射成当前语言的用户说明（不含底层英文异常）；技术信息只进入详情。 EN: Map handoff state to a localised user message (never raw English exception text); technical data goes only into Details."
        code = str(getattr(exc, "code", "") or "")
        state = str((inspection or {}).get("state") or "")
        if code == "handoff_previous_failed":
            return _tr("ui.update.handoff.previous_failed")
        if code in ("handoff_cancelled", "launcher_cancelled"):
            return _tr("ui.update.handoff.cancelled")
        if code == "handoff_foreign" or state == "foreign":
            return _tr("ui.update.handoff.foreign")
        if code in ("handoff_access_denied", "handoff_mutex_unavailable") or str((inspection or {}).get("code") or "") == "handoff_access_denied":
            return _tr("ui.update.handoff.access_denied")
        if code == "handoff_archive_failed":
            return _tr("ui.update.handoff.archive_failed")
        if state == "active" or code == "handoff_in_progress" or code.startswith("active"):
            return _tr("ui.update.handoff.busy")
        if state == "uncertain" or code in ("handoff_uncertain", "handoff_record_unreadable", "handoff_state_corrupt"):
            return _tr("ui.update.handoff.uncertain")
        return _tr("ui.update.handoff.failed", _0=code or "handoff_unknown")

    def _handoff_technical_text(self, exc, inspection):
        "ZH: 生成可复制的技术详情（错误码、只读检查证据、路径）；不包含安装器执行权限。 EN: Build copyable technical details (error code, read-only inspection evidence, paths); grants no installer execution rights."
        try:
            code = str(getattr(exc, "code", "") or "")
            message = str(getattr(exc, "detail", "") or getattr(exc, "message", "") or exc)
        except Exception:
            code, message = "", ""
        order = ("state", "code", "active", "reclaimable", "detail", "identity", "same_plan", "existing",
                 "evidence", "paths")
        summary = {}
        for k in order:
            if isinstance(inspection, dict) and k in inspection:
                summary[k] = inspection[k]
        lines = [_tr("ui.update.handoff.technical"),
                 "%s: %s" % ("error_code", code or "unknown"),
                 "%s: %s" % ("error_detail", message)]
        try:
            lines.append(json.dumps(summary, ensure_ascii=False, indent=1, default=str))
        except Exception:
            lines.append(str(summary))
        return "\n".join(lines)

    def _resolve_update_handoff_block(self, exc, fresh_plan):
        "ZH: 交接判断不明/活动冲突时保留保护并给出“重新检测/查看详情”；重新检测确认结束后仅重试同一验证计划，不绕验签/降级/权限；重试结果仍走统一结果分类，只有本次确认 started 才返回 retry_ok，复用/准备/失败/取消均不退出。返回 retry_ok/blocked/reused/preparing/previous_failed/failed/cancelled。 EN: On uncertain/active handoff conflicts keep protection and offer Re-check/View details; after a confirmed-ended re-check retry only the same verified plan without bypassing verification/downgrade/permissions; the retry result still goes through the unified outcome classification so only a confirmed started handoff returns retry_ok, while reuse/preparing/failure/cancel never exit. Returns retry_ok/blocked/reused/preparing/previous_failed/failed/cancelled."
        try:
            from .. import update_launcher as ul
            from .update_dialogs import HandoffBlockedDialog
        except Exception:
            return "blocked"
        inspection = self._update_handoff_inspection(fresh_plan, exc)
        message = self._handoff_localized_message(exc, inspection)
        self._update_handoff_notice_text = message
        self._last_handoff_outcome_message = message
        while True:
            dlg = HandoffBlockedDialog(self, inspection=inspection, message=message,
                                       technical=self._handoff_technical_text(exc, inspection))
            try:
                dlg.exec()
                choice = str(getattr(dlg, "choice", "close") or "close")
            finally:
                try:
                    dlg.deleteLater()
                except Exception:
                    pass
            if choice != "recheck":
                return "blocked"
            try:
                again = ul.inspect_handoff(cache_dir=fresh_plan.get("cache_dir") or (Path(self._cache_root) / "software_downloads"),
                                           plan=fresh_plan, timeout=45.0)
            except Exception as e:
                again = {"schema": 1, "state": "uncertain", "active": True, "reclaimable": False,
                         "code": "handoff_inspect_failed", "detail": type(e).__name__ + ": " + str(e)}
            state = str((again or {}).get("state") or "")
            if state in ("ended", "empty"):
                try:
                    info = self._launch_update_handoff(fresh_plan)
                except Exception as exc2:
                    code2 = str(getattr(exc2, "code", "") or "")
                    if self._is_handoff_conflict_error(exc2):
                        exc = exc2
                        inspection = self._update_handoff_inspection(fresh_plan, exc2)
                        message = self._handoff_localized_message(exc2, inspection)
                        self._update_handoff_notice_text = message
                        self._last_handoff_outcome_message = message
                        continue
                    # ZH: 重新检测后的重试若遇到前次并发尝试失败/取消或其他启动失败，直接作为明确失败返回，不循环弹保护框，也不退出。 EN: If the post-recheck retry hits a previously failed/cancelled concurrent attempt or another launch failure, return it as an explicit failure without looping the protection dialog or exiting.
                    if code2 == "handoff_previous_failed":
                        outcome = "previous_failed"
                        msg2 = self._handoff_outcome_message("previous_failed")
                    elif code2 in ("handoff_cancelled", "launcher_cancelled"):
                        outcome = "cancelled"
                        msg2 = self._handoff_outcome_message("cancelled")
                    else:
                        outcome = "failed"
                        msg2 = _tr("ui.update.handoff.failed", _0=code2 or "launcher_failed")
                    self._last_handoff_info = None
                    self._last_handoff_outcome = outcome
                    self._last_handoff_outcome_message = msg2
                    self._update_handoff_notice_text = msg2
                    return outcome
                outcome = self._handoff_outcome(info)
                self._last_handoff_info = dict(info) if isinstance(info, dict) else None
                self._last_handoff_outcome = outcome
                if outcome == "started":
                    self._update_handoff_notice_text = ""
                    self._last_handoff_outcome_message = ""
                    return "retry_ok"
                msg2 = self._handoff_outcome_message(outcome, info)
                self._update_handoff_notice_text = msg2
                self._last_handoff_outcome_message = msg2
                return outcome
            inspection = again
            if state == "active":
                message = _tr("ui.update.handoff.rechecked_active")
            elif state == "foreign":
                message = _tr("ui.update.handoff.rechecked_foreign")
            elif state == "uncertain":
                message = _tr("ui.update.handoff.rechecked_uncertain")
            else:
                message = _tr("ui.update.handoff.rechecked_failed")
            self._update_handoff_notice_text = message
            self._last_handoff_outcome_message = message

    def _confirm_install_ready(self, dialog, plan, *, manual=False):
        "ZH: 显示一次“更新已准备好”确认；弹窗前冻结目标，确认后再校验版本、固件与快照，任一变化都取消并要求重新确认。 EN: Show the single “Update is ready” confirmation; freeze targets before the dialog and recheck version, firmware and snapshot after confirmation, cancelling and requiring fresh confirmation on any change."
        self._pending_update_exit = None
        try:
            fresh = self._verify_update_plan(plan)
        except Exception as exc:
            msg = _tr("ui.update.install_recheck_failed", _0=str(exc))
            try:
                if dialog is not None:
                    dialog._verified_plan = None
                    if hasattr(dialog, "btn_install"):
                        dialog.btn_install.setEnabled(False)
                    dialog._download["phase"] = "failed"
                    dialog._download["message"] = msg
                    dialog._set_display_text("status", dialog._state_text(dialog._dec) + "\n" + msg, dialog.status.setText)
            except Exception:
                pass
            self._log("ERROR", _tr("ui.update.title"), msg)
            return "later"
        current_v = str(getattr(self.software, "host_version", APP_VERSION))
        target_v = str(fresh.get("version") or ((self._active_update_target() or {}).get("version") or ""))
        if str(fresh.get("current_version", current_v)) != current_v:
            msg = _tr("ui.update.exit.version_changed")
            self._show_install_error(msg)
            return "later"
        busy, fw_detail = self._firmware_busy()
        if busy:
            self._show_install_error(self._exit_failure_message("firmware_busy", fw_detail))
            return "later"
        frozen = self._freeze_exit_targets()
        entries = list(frozen.get("entries") or [])
        unconf0 = [e["name"] for e in entries if e.get("state") == "stop_unconfirmed"]
        if unconf0:
            self._show_install_error(_tr("ui.update.exit.blocked_stop_unconfirmed", _0=", ".join(unconf0)))
            return "later"
        warning = ""
        if entries:
            labels = []
            for e in entries:
                label = str(e.get("name") or e.get("key") or "?")
                if e.get("recording"):
                    label += " · " + _tr("ui.update.recording_tag")
                labels.append(label)
            warning = _tr("ui.update.install_ready.active", _0=", ".join(labels))
        dlg = UpdateReadyDialog(self, current_version=current_v, target_version=target_v, active_warning=warning)
        self._install_confirm_prompting = True
        try:
            dlg.exec()
            choice = str(getattr(dlg, "choice", "later") or "later")
        finally:
            self._install_confirm_prompting = False
            try:
                dlg.deleteLater()
            except Exception:
                pass
        ident = str(fresh.get("identity") or fresh.get("asset_sha256") or "")
        if choice == "folder":
            self._open_plan_folder(fresh)
            choice = "later"
        if choice != "install":
            if ident:
                self._update_prompted_identities.add(ident)
            return "later"
        if ident:
            self._update_prompted_identities.add(ident)
        # ZH: 确认后、发出任何 STOP 前再次校验版本、固件与冻结目标。 EN: After confirmation and before any STOP, recheck version, firmware and frozen targets.
        try:
            fresh2 = self._verify_update_plan(fresh)
        except Exception as exc:
            self._show_install_error(_tr("ui.update.install_recheck_failed", _0=str(exc)))
            return "later"
        current_v2 = str(getattr(self.software, "host_version", APP_VERSION))
        if str(fresh2.get("current_version", current_v2)) != current_v2:
            self._show_install_error(_tr("ui.update.exit.version_changed"))
            return "later"
        busy, fw_detail = self._firmware_busy()
        if busy:
            self._show_install_error(self._exit_failure_message("firmware_busy", fw_detail))
            return "later"
        valid, detail = self._exit_targets_valid(frozen, "pre")
        if not valid:
            self._show_install_error(self._exit_failure_message("target_changed", detail))
            return "later"
        unconf = [e["name"] for e in self._exit_active_entries() if e.get("state") == "stop_unconfirmed"]
        if unconf:
            self._show_install_error(_tr("ui.update.exit.blocked_stop_unconfirmed", _0=", ".join(unconf)))
            return "later"
        self._pending_update_exit = {"snapshot": frozen.get("snapshot") or {},
                                     "entries": entries,
                                     "recorders": dict(frozen.get("recorders") or {}),
                                     "identity": ident, "frozen_at": time.monotonic()}
        return "install"

    def _open_plan_folder(self, plan):
        "ZH: 打开已核验更新资产所在目录（仅打开文件夹，不执行文件）。 EN: Open the folder containing the verified update asset (never execute it)."
        p = str(plan.get("installer_path") or plan.get("path") or "")
        if not p:
            return
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(p).parent)))
        except Exception:
            pass

    def _active_update_target(self):
        try:
            return (self.software.decision(self.components.installed_versions()) or {}).get("target")
        except Exception:
            return None

    def _set_update_lock(self, locked: bool):
        "ZH: 交接期间禁用开始/记录/设备/批量停止/时间轴入口并记住原启用态，防止确认后又启动新操作；错误中止时恢复并由刷新纠正。 EN: Disable start/record/device/batch-stop/timeline entries during handoff while remembering prior enabled states, so no new work starts after confirmation; restore on abort and let refresh correct."
        locked = bool(locked)
        names = ("main_btn", "stop_all_btn", "record_btn", "btn_connect_serial", "tl_play", "tl_record", "tl_stop", "timeline")
        if locked:
            prev = {}
            for name in names:
                wd = getattr(self, name, None)
                if wd is None:
                    continue
                try:
                    prev[name] = bool(wd.isEnabled())
                except Exception:
                    pass
                try:
                    wd.setEnabled(False)
                except Exception:
                    pass
            self._update_lock_enabled = prev
        else:
            prev = getattr(self, "_update_lock_enabled", {}) or {}
            for name in names:
                wd = getattr(self, name, None)
                if wd is None:
                    continue
                try:
                    wd.setEnabled(bool(prev.get(name, True)))
                except Exception:
                    pass
            self._update_lock_enabled = {}
        self._install_exit_in_progress = locked

    # ------------------------------------------------------------------ pending launcher readiness | ZH: 启动器就绪待确认（异步）
    def _present_handoff_result_notice(self, outcome, msg, fresh, info=None):
        "ZH: 普通复用/准备：不弹 QMessageBox、不写 ERROR；释放退出锁并保留窗口/计划/工作区，在既有状态栏任务项与详情层显示非阻塞简短提示。 EN: Ordinary reuse/preparing: no QMessageBox and no ERROR log; release the exit lock, keep window/plan/workspace and show a concise non-blocking notice in the existing status-bar task item/details."
        detail = self._handoff_outcome_detail(outcome, info)
        self._last_handoff_plan = dict(fresh) if isinstance(fresh, dict) else None
        self._last_handoff_outcome = str(outcome)
        self._last_handoff_outcome_message = str(msg or "")
        self._update_handoff_notice_text = str(msg or "")
        self._abort_install_exit(str(msg or ""), show_dialog=False, handoff_state=str(outcome), notice=str(msg or ""))
        self._present_handoff_notice(str(outcome), str(msg or ""), detail=detail, plan=fresh)
        try:
            self._log("INFO", _tr("ui.update.title"), "handoff " + str(outcome) + "; window kept; non-blocking status notice")
        except Exception:
            pass

    def _present_cancelled_notice(self, fresh=None, info=None):
        "ZH: 已取消等待/交接：不弹模态警告；释放退出锁并在状态栏提示启动器不会后台安装，可稍后重试。 EN: Cancelled waiting/handoff: no modal warning; release the exit lock and tell in the status bar that no background install will occur; retry remains available."
        msg = _tr("ui.update.handoff.cancelled_notice")
        detail = _tr("ui.update.handoff.cancelled_detail")
        if isinstance(fresh, dict):
            self._last_handoff_plan = dict(fresh)
        self._last_handoff_outcome = "cancelled"
        self._last_handoff_outcome_message = msg
        self._update_handoff_notice_text = msg
        self._abort_install_exit(msg, show_dialog=False, handoff_state="cancelled", notice=msg)
        self._present_handoff_notice("cancelled_notice", msg, detail=detail, plan=self._last_handoff_plan)
        try:
            self._log("INFO", _tr("ui.update.title"), "handoff waiting cancelled; installer not started")
        except Exception:
            pass

    def _ensure_handoff_confirm_timer(self):
        if self._handoff_confirm_timer is None:
            timer = QTimer(self)
            timer.setInterval(120)
            timer.timeout.connect(self._poll_handoff_confirmation)
            self._handoff_confirm_timer = timer
        if not self._handoff_confirm_timer.isActive():
            self._handoff_confirm_timer.start()

    def _stop_handoff_confirm_timer(self):
        try:
            if self._handoff_confirm_timer is not None:
                self._handoff_confirm_timer.stop()
        except Exception:
            pass

    def _enter_pending_handoff(self, info, fresh):
        "ZH: 进入可恢复的待确认状态：未收到本任务可信 waiting 前不退出、不关闭、不重复启动；QTimer 非阻塞轮询，GUI 保持响应。 EN: Enter a recoverable pending-confirmation state: no exit/close/second start before trusted waiting for this task; a QTimer polls non-blockingly so the GUI stays responsive."
        if not isinstance(info, dict):
            msg = _tr("ui.update.handoff.failed", _0="launcher_unconfirmed")
            self._last_handoff_outcome = "failed"
            self._update_handoff_notice_text = msg
            self._abort_install_exit(msg, show_dialog=True, handoff_state="failed", notice=msg)
            return False
        token = str(info.get("launch_token") or "")
        launcher_pid = info.get("launcher_pid")
        original_pid = info.get("original_pid")
        if (not token or type(launcher_pid) is not int or launcher_pid <= 0
                or original_pid != os.getpid() or str(info.get("identity") or "") != str((fresh or {}).get("identity") or "")):
            msg = _tr("ui.update.handoff.failed", _0="launcher_unconfirmed")
            self._last_handoff_info = dict(info)
            self._last_handoff_outcome = "failed"
            self._last_handoff_outcome_message = msg
            self._update_handoff_notice_text = msg
            self._abort_install_exit(msg, show_dialog=True, handoff_state="failed", notice=msg)
            try:
                self._log("ERROR", _tr("ui.update.title"), "pending launcher result lacks trusted ownership/identity")
            except Exception:
                pass
            return False
        now = time.monotonic()
        timeout_s = float(info.get("confirmation_timeout_seconds") or 3.0)
        self._pending_handoff = {
            "info": dict(info), "plan": dict(fresh) if isinstance(fresh, dict) else {},
            "started_at": now, "slow_deadline": now + max(0.5, timeout_s),
            "max_deadline": now + max(60.0, timeout_s + 60.0),
            "slow_notified": False, "reason": "starting",
            "cancel_requested": False, "cancel_reason": "", "cancel_after_close": False,
            "cancel_retry_at": 0.0, "withdraw_notice": "", "cancel_confirmed": False,
        }
        self._last_handoff_info = dict(info)
        self._last_handoff_plan = dict(fresh) if isinstance(fresh, dict) else None
        self._last_handoff_outcome = "confirming"
        msg = self._handoff_outcome_message("confirming")
        self._last_handoff_outcome_message = msg
        self._update_handoff_state = "confirming"
        self._update_handoff_notice_text = msg
        self._present_handoff_notice("confirming", msg, detail=self._handoff_outcome_detail("confirming", info), plan=fresh)
        try:
            self._log("INFO", _tr("ui.update.title"), "handoff awaiting readiness confirmation; launcher_pid=%s" % launcher_pid)
        except Exception:
            pass
        # Non-blocking immediate check; if readiness is already present, complete synchronously.
        first = self._poll_handoff_confirmation(initial=True)
        if first == "started":
            return True
        if first in ("failed", "cancelled"):
            return False
        self._ensure_handoff_confirm_timer()
        return False

    def _present_withdraw_notice(self, pending, *, slow=False):
        state = "withdrawing_slow" if slow else "withdrawing"
        msg = self._handoff_outcome_message(state)
        detail = self._handoff_outcome_detail(state, None, slow=slow, reason=str((pending or {}).get("reason") or ""))
        self._last_handoff_outcome = state
        self._last_handoff_outcome_message = msg
        self._update_handoff_state = state
        self._update_handoff_notice_text = msg
        self._present_handoff_notice(state, msg, detail=detail, plan=(pending or {}).get("plan"), slow=slow)

    def _complete_cancel_lost_to_started(self, *, info=None, plan=None, res=None):
        "ZH: 取消到达时安装器已实际启动：绝不声称已取消/已停止，按已确认启动处理并仅关闭一次窗口。 EN: Cancellation arrived after the installer actually started: never claim cancelled/stopped; treat as confirmed start and close this window exactly once."
        self._stop_handoff_confirm_timer()
        pending = self._pending_handoff if isinstance(self._pending_handoff, dict) else {}
        self._pending_handoff = None
        base = dict(info or pending.get("info") or self._last_handoff_info or {})
        base.update({"outcome": "started", "started": True, "exit_allowed": True, "confirmed_started": True,
                     "pending_confirmation": False, "status": "installer_started", "code": ""})
        self._last_handoff_info = base
        self._last_handoff_outcome = "started"
        self._last_handoff_outcome_message = ""
        self._update_handoff_state = "handoff"
        self._update_handoff_notice_text = ""
        self._clear_handoff_notice(render=False)
        try:
            self._log("WARN", _tr("ui.update.title"), "cancellation arrived after installer started; not claiming stopped; closing this window once")
        except Exception:
            pass
        if self._install_exit_active:
            return "started"
        self._install_exit_active = True
        QTimer.singleShot(0, self._close_for_update)
        return "started"

    def _finalize_handoff_record(self, *, mode="cancel", reason="user_cancel", attempt=0):
        "ZH: 撤回已确认后，异步重试把最终状态/lock 记录写完整（超时写 failed/launcher_not_ready；手动/外部取消写 cancelled + cancel_token），不在 UI 线程做长重试；每 250ms 短尝试，最多 12 次。 EN: After withdrawal is confirmed, asynchronously retry finishing the terminal state/lock record (timeout writes failed/launcher_not_ready; manual/external cancel writes cancelled + cancel_token); never a long UI-thread retry; short attempts every 250ms, at most 12."
        info = getattr(self, "_last_handoff_info", None)
        plan = getattr(self, "_last_handoff_plan", None)
        if not isinstance(info, dict) or not isinstance(plan, dict):
            return False
        try:
            from .. import update_launcher as ul
        except Exception:
            return False
        done = False
        try:
            if mode == "timeout_failed":
                res = ul.mark_handoff_failed(info, code="launcher_not_ready",
                                             message="update launcher not ready before confirmation timeout; cancelled stale attempt",
                                             plan=plan, pid=os.getpid())
                done = bool((res or {}).get("ok"))
            else:
                res = ul.cancel_pending_handoff(info, reason=str(reason or "user_cancel"), plan=plan, pid=os.getpid())
                writes = (res or {}).get("writes") or {}
                done = bool(writes.get("state_written") and (writes.get("lock_written") or writes.get("lock_read") != "ok"))
        except Exception:
            done = False
        if not done and attempt < 12 and not getattr(self, "_closed", False):
            QTimer.singleShot(120, lambda: self._finalize_handoff_record(mode=mode, reason=reason, attempt=attempt + 1))
        return done

    def _handle_cancel_confirmed(self, *, info=None, plan=None, res=None, schedule_close=True):
        "ZH: 启动器已确认撤回：超时原因按失败完成（launcher_not_ready），手动/外部取消按已取消完成；撤回时关窗的请求在确认后关闭窗口。 EN: Launcher confirmed withdrawal: timeout reason finishes as failure (launcher_not_ready), manual/external cancel finishes as cancelled; a close-during-withdrawal request closes the window after confirmation."
        pending = self._pending_handoff if isinstance(self._pending_handoff, dict) else {}
        close_after = bool(pending.get("cancel_after_close"))
        reason = str(pending.get("cancel_reason") or "")
        if reason == "confirmation_timeout":
            raw = "update launcher not ready before confirmation timeout; cancelled stale attempt"
            try:
                from .. import update_launcher as ul
                ul.mark_handoff_failed(info or dict(pending.get("info") or {}), code="launcher_not_ready",
                                       message=raw, plan=plan or dict(pending.get("plan") or {}), pid=os.getpid())
            except Exception:
                pass
            if close_after:
                self._stop_handoff_confirm_timer()
                self._pending_handoff = None
                self._last_handoff_outcome = "failed"
                self._update_handoff_state = "failed"
                self._abort_install_exit("", show_dialog=False, handoff_state="failed")
                try:
                    self._log("INFO", _tr("ui.update.title"), "handoff timeout withdraw confirmed for window close; closing")
                except Exception:
                    pass
                self._finalize_handoff_record(mode="timeout_failed")
                if schedule_close:
                    QTimer.singleShot(0, self.close)
                return "failed"
            msg = _tr("ui.update.handoff.failed", _0="launcher_not_ready")
            out = self._fail_pending_handoff("launcher_not_ready", msg, info=info, plan=plan)
            self._finalize_handoff_record(mode="timeout_failed")
            return out
        cancel_reason = str(pending.get("cancel_reason") or "user_cancel")
        if close_after:
            self._finish_pending_cancelled(_tr("ui.update.handoff.cancelled_notice"), info=info, plan=plan)
            self._finalize_handoff_record(mode="cancel", reason=cancel_reason)
            if schedule_close:
                QTimer.singleShot(0, self.close)
            return "cancelled"
        self._finish_pending_cancelled(_tr("ui.update.handoff.cancelled_notice"), info=info, plan=plan)
        self._finalize_handoff_record(mode="cancel", reason=cancel_reason)
        return "cancelled"

    def _start_pending_withdraw(self, reason, *, schedule_close=True):
        "ZH: 统一手动取消、超时、关窗与外部取消：立即撤销本窗口退出意图、进入 withdrawing（确认前不显示已取消/不放行第二份），非阻塞写取消信号并继续跟踪。 EN: Unify manual cancel, timeout, window close and external cancel: immediately revoke this window exit intent, enter withdrawing (never show cancelled or allow a second task before confirmation), write the cancellation signal non-blockingly and keep tracking."
        pending = self._pending_handoff
        if not isinstance(pending, dict):
            return {"ok": True, "requested": True, "confirmed": True, "status": "cancelled"}
        now = time.monotonic()
        if not pending.get("cancel_requested"):
            pending["cancel_requested"] = True
            pending["cancel_reason"] = str(reason or "user_cancel")
            pending["withdraw_started_at"] = now
        if reason == "window_close":
            pending["cancel_after_close"] = True
        self._install_exit_active = False
        info = dict(pending.get("info") or {})
        plan = dict(pending.get("plan") or {})
        res = {}
        try:
            from .. import update_launcher as ul
            res = ul.cancel_pending_handoff(info, reason=str(pending.get("cancel_reason") or reason or "user_cancel"),
                                            plan=plan, pid=os.getpid())
        except Exception as exc:
            res = {"ok": False, "requested": False, "confirmed": False, "code": type(exc).__name__,
                   "status": "cancel_unconfirmed", "message": str(exc)}
        pending = self._pending_handoff
        if not isinstance(pending, dict):
            return res if isinstance(res, dict) else {"ok": False}
        pending["last_cancel_result"] = dict(res) if isinstance(res, dict) else {}
        pending["cancel_retry_at"] = now + 0.25
        if not isinstance(res, dict):
            res = {}
        if res.get("started") or res.get("code") == "already_started":
            if isinstance(res.get("confirmation"), dict) and res.get("confirmation"):
                self._last_handoff_check = dict(res.get("confirmation"))
            self._complete_cancel_lost_to_started(info=info, plan=plan, res=res)
            return res
        if res.get("confirmed"):
            if isinstance(res.get("confirmation"), dict) and res.get("confirmation"):
                self._last_handoff_check = dict(res.get("confirmation"))
            self._handle_cancel_confirmed(info=info, plan=plan, res=res, schedule_close=schedule_close)
            return res
        slow = not bool(res.get("requested"))
        self._present_withdraw_notice(pending, slow=slow)
        try:
            self._log("INFO", _tr("ui.update.title"), "handoff withdrawal requested; requested=%s confirmed=%s code=%s" % (bool(res.get("requested")), bool(res.get("confirmed")), res.get("code")))
        except Exception:
            pass
        self._ensure_handoff_confirm_timer()
        return res
    def _pending_result_code(self):
        pending = getattr(self, "_pending_handoff", None)
        if isinstance(pending, dict):
            return "pending"
        st = str(getattr(self, "_last_handoff_outcome", "") or getattr(self, "_update_handoff_state", "") or "")
        if st in ("started", "handoff"):
            return "started"
        if st == "cancelled":
            return "cancelled"
        if st in ("failed", "previous_failed"):
            return "failed"
        return "pending"

    def _poll_withdraw_confirmation(self, pending, *, info, plan, ul):
        "ZH: 撤回中轮询：重试取消信号/短写入、核对启动器确认；确认前保持 withdrawing（不显示已取消、不放行第二份、不退出）；安装器已启动则按 started 处理。 EN: Poll while withdrawing: retry cancel signal/short writes and check launcher confirmation; stay withdrawing until confirmation (never cancelled/second task/exit); treat installer-started evidence as started."
        now = time.monotonic()
        res = pending.get("last_cancel_result") if isinstance(pending.get("last_cancel_result"), dict) else {}
        if now >= float(pending.get("cancel_retry_at") or 0):
            try:
                res = ul.cancel_pending_handoff(info, reason=str(pending.get("cancel_reason") or "user_cancel"),
                                                plan=plan, pid=os.getpid()) if ul is not None else {}
            except Exception as exc:
                res = {"ok": False, "requested": False, "confirmed": False, "code": type(exc).__name__}
            pending["last_cancel_result"] = dict(res) if isinstance(res, dict) else {}
            pending["cancel_retry_at"] = now + 0.25
            if not isinstance(res, dict):
                res = {}
            if res.get("started") or res.get("code") == "already_started":
                if isinstance(res.get("confirmation"), dict) and res.get("confirmation"):
                    self._last_handoff_check = dict(res.get("confirmation"))
                return self._complete_cancel_lost_to_started(info=info, plan=plan, res=res)
            if res.get("confirmed"):
                if isinstance(res.get("confirmation"), dict) and res.get("confirmation"):
                    self._last_handoff_check = dict(res.get("confirmation"))
                return self._handle_cancel_confirmed(info=info, plan=plan, res=res, schedule_close=True)
        if not isinstance(res, dict):
            res = {}
        conf = {}
        if ul is not None:
            try:
                conf = ul.check_cancel_confirmation(info, plan=plan, pid=os.getpid())
            except Exception as exc:
                conf = {"decision": "pending", "reason": "confirm_error:" + type(exc).__name__, "message": str(exc)}
        else:
            conf = {"decision": "pending", "reason": "launcher_import_failed"}
        self._last_handoff_check = dict(conf) if isinstance(conf, dict) else {}
        dec = str((conf or {}).get("decision") or "pending")
        if dec == "confirmed":
            return self._handle_cancel_confirmed(info=info, plan=plan, res=res, schedule_close=True)
        if dec == "started":
            return self._complete_cancel_lost_to_started(info=info, plan=plan, res=res)
        pending["reason"] = str((conf or {}).get("reason") or "withdrawing")
        requested = bool(res.get("requested"))
        elapsed = now - float(pending.get("withdraw_started_at") or now)
        slow = (not requested) or elapsed >= 1.5
        state = "withdrawing_slow" if slow else "withdrawing"
        msg = self._handoff_outcome_message(state)
        detail = self._handoff_outcome_detail(state, None, slow=slow, reason=str(pending.get("reason") or ""))
        if self._update_handoff_state != state or self._update_handoff_notice_text != msg:
            self._last_handoff_outcome = state
            self._last_handoff_outcome_message = msg
            self._update_handoff_state = state
            self._update_handoff_notice_text = msg
            self._present_handoff_notice(state, msg, detail=detail, plan=plan, slow=slow)
            try:
                self._log("INFO", _tr("ui.update.title"), "handoff withdrawal still unconfirmed; reason=" + str(pending.get("reason") or ""))
            except Exception:
                pass
        return "pending"

    def _poll_handoff_confirmation(self, initial=False):
        "ZH: 非阻塞核对：撤回中先按取消确认流程处理（确认前绝不退出/不显示已取消/不放行第二份）；未撤回时仅可信 ready 完成退出一次；failed/exited 明确失败并保留窗口；开始阶段超时触发统一撤回而不是直接失败；starting/缺失/旧代/矛盾/读失败继续待确认，不递归泵事件、不 sleep。 EN: Non-blocking poll: while withdrawing, use the cancellation-confirmation path first (never exit/show cancelled/allow a second task before confirmation); otherwise only trusted ready completes one exit; failed/exited fail explicitly and keep the window; initial timeout triggers unified withdrawal instead of direct failure; starting/missing/old/contradictory/read failures stay pending, never sleeping or recursively pumping events."
        pending = getattr(self, "_pending_handoff", None)
        if not isinstance(pending, dict):
            self._stop_handoff_confirm_timer()
            return None
        if getattr(self, "_install_exit_active", False):
            self._stop_handoff_confirm_timer()
            return "started"
        info = dict(pending.get("info") or {})
        plan = dict(pending.get("plan") or {})
        try:
            from .. import update_launcher as ul
        except Exception as exc:
            ul = None
            ev = {"decision": "pending", "reason": "launcher_import_failed:" + type(exc).__name__, "status": ""}
        if pending.get("cancel_requested"):
            return self._poll_withdraw_confirmation(pending, info=info, plan=plan, ul=ul)
        if ul is not None:
            try:
                ev = ul.check_handoff_readiness(info, plan=plan, pid=os.getpid())
            except Exception as exc:
                ev = {"decision": "pending", "reason": "readiness_error:" + type(exc).__name__, "message": str(exc), "status": ""}
        self._last_handoff_check = dict(ev) if isinstance(ev, dict) else {}
        dec = str((ev or {}).get("decision") or "pending")
        reason = str((ev or {}).get("reason") or "pending")
        pending["reason"] = reason
        now = time.monotonic()
        if dec == "ready":
            mark = None
            if ul is not None:
                try:
                    mark = ul.mark_handoff_ready(info, plan=plan, pid=os.getpid())
                except Exception as exc:
                    mark = {"ok": False, "code": "write_failed", "error": str(exc)}
            if isinstance(mark, dict) and mark.get("ok") is False:
                if str(mark.get("code") or "") == "cancel_marker":
                    self._start_pending_withdraw("external_cancel")
                    return self._pending_result_code()
                pending["reason"] = "ready_publication_retry"
                return "pending"
            self._complete_pending_handoff_success(ev)
            return "started"
        if dec == "cancelled":
            self._start_pending_withdraw("external_cancel")
            return self._pending_result_code()
        if dec == "failed":
            code = str((ev or {}).get("code") or "launcher_failed")
            msg = _tr("ui.update.handoff.failed", _0=code)
            return self._fail_pending_handoff(code, msg, info=info, plan=plan, ev=ev)
        if dec == "exited":
            code = str((ev or {}).get("code") or "launcher_failed")
            raw = str((ev or {}).get("message") or "update launcher exited before confirming readiness")
            if ul is not None:
                try:
                    ul.mark_handoff_failed(info, code=code, message=raw, plan=plan, pid=os.getpid())
                except Exception:
                    pass
            msg = _tr("ui.update.handoff.failed", _0=code)
            return self._fail_pending_handoff(code, msg, info=info, plan=plan, ev=ev)
        # Pending/invalid/contradictory/starting/missing/old-generation/read-failure: never authorise exit.
        if now >= float(pending.get("max_deadline") or (now + 60.0)):
            self._start_pending_withdraw("confirmation_timeout")
            return self._pending_result_code()
        slow_due = now >= float(pending.get("slow_deadline") or now)
        if slow_due and not pending.get("slow_notified"):
            pending["slow_notified"] = True
            state = "confirming_slow"
            msg = self._handoff_outcome_message(state)
            detail = self._handoff_outcome_detail(state, info, slow=True, reason=reason)
            self._last_handoff_outcome = state
            self._last_handoff_outcome_message = msg
            self._update_handoff_state = state
            self._update_handoff_notice_text = msg
            self._present_handoff_notice(state, msg, detail=detail, plan=plan, slow=True)
            try:
                self._log("INFO", _tr("ui.update.title"), "handoff still awaiting readiness confirmation; reason=" + reason)
            except Exception:
                pass
        return "pending"
    def _complete_pending_handoff_success(self, ev=None):
        "ZH: 收到可信就绪后才授权退出一次：停轮询、清非阻塞提示、安排关闭窗口；其它窗口/旧代绝不触发。 EN: Only after trusted readiness is received authorise one exit: stop polling, clear the non-blocking notice and schedule close; other windows/old generations never trigger this."
        pending = self._pending_handoff
        if isinstance(pending, dict) and pending.get("cancel_requested"):
            return
        self._stop_handoff_confirm_timer()
        self._pending_handoff = None
        info = dict((pending or {}).get("info") or self._last_handoff_info or {})
        info.update({"outcome": "started", "started": True, "exit_allowed": True, "confirmed_started": True,
                     "pending_confirmation": False, "status": str((ev or {}).get("status") or "waiting")})
        self._last_handoff_info = info
        self._last_handoff_outcome = "started"
        self._last_handoff_outcome_message = ""
        self._update_handoff_state = "handoff"
        self._update_handoff_notice_text = ""
        self._clear_handoff_notice(render=False)
        if self._install_exit_active:
            return
        self._install_exit_active = True
        try:
            self._log("INFO", _tr("ui.update.title"), _tr("ui.update.exit.launcher_started"))
        except Exception:
            pass
        QTimer.singleShot(0, self._close_for_update)

    def _fail_pending_handoff(self, code, msg, *, info=None, plan=None, ev=None):
        "ZH: 待确认期间失败/退出：停轮询、保留窗口/工作区、显示真正失败原因并允许重试。 EN: Failure/exit while pending: stop polling, keep window/workspace, show genuine failure reason and allow retry."
        self._stop_handoff_confirm_timer()
        pending = self._pending_handoff
        self._pending_handoff = None
        base_info = dict(info or (pending or {}).get("info") or {})
        base_info.update({"outcome": "failed", "started": False, "exit_allowed": False, "status": "failed",
                          "code": str(code or "launcher_failed"), "message": str(msg or "")})
        self._last_handoff_info = base_info
        self._last_handoff_outcome = "failed"
        self._last_handoff_outcome_message = str(msg or "")
        self._update_handoff_notice_text = str(msg or "")
        self._update_handoff_state = "failed"
        self._abort_install_exit(str(msg or ""), show_dialog=True, handoff_state="failed", notice=str(msg or ""))
        return "failed"

    def _finish_pending_cancelled(self, msg, *, info=None, plan=None):
        "ZH: 取消/外部取消后释放退出锁、保留窗口与已下载计划，显示非阻塞已取消提示，可稍后重试。 EN: After cancel/external cancellation release the exit lock, keep window and downloaded plan, show a non-blocking cancelled notice; retry remains available."
        self._stop_handoff_confirm_timer()
        pending = self._pending_handoff
        self._pending_handoff = None
        base_info = dict(info or (pending or {}).get("info") or {})
        base_info.update({"outcome": "cancelled", "started": False, "exit_allowed": False, "status": "cancelled"})
        self._last_handoff_info = base_info
        if isinstance(plan, dict):
            self._last_handoff_plan = dict(plan)
        elif isinstance((pending or {}).get("plan"), dict):
            self._last_handoff_plan = dict((pending or {}).get("plan"))
        self._last_handoff_outcome = "cancelled"
        self._last_handoff_outcome_message = str(msg or "")
        self._update_handoff_notice_text = str(msg or "")
        self._abort_install_exit(str(msg or ""), show_dialog=False, handoff_state="cancelled", notice=str(msg or ""))
        self._present_handoff_notice("cancelled_notice", str(msg or ""), detail=_tr("ui.update.handoff.cancelled_detail"), plan=self._last_handoff_plan)
        try:
            self._log("INFO", _tr("ui.update.title"), "handoff waiting cancelled; installer not started")
        except Exception:
            pass

    def _cancel_pending_handoff(self, reason="user_cancel"):
        "ZH: 统一撤回入口（手动取消/窗口关闭）：启动非阻塞撤回流程并立刻核对一次；仅当取消已确认（或安装器已确认启动）才返回 True；确认前保持 withdrawing/窗口，不显示已取消、不放行第二份、不阻塞 UI。 EN: Unified withdrawal entry (manual cancel/window close): start non-blocking withdrawal and check once; return True only when cancellation is confirmed (or installer start is confirmed); before confirmation keep withdrawing/window, never show cancelled, allow no second task, never block the UI."
        pending = getattr(self, "_pending_handoff", None)
        if not isinstance(pending, dict):
            return True
        try:
            self._start_pending_withdraw(str(reason or "user_cancel"), schedule_close=False)
        except Exception as exc:
            try:
                self._log("ERROR", _tr("ui.update.title"), "cancel handoff failed: " + type(exc).__name__ + ": " + str(exc))
            except Exception:
                pass
            return False
        try:
            self._poll_handoff_confirmation()
        except Exception:
            pass
        return not isinstance(getattr(self, "_pending_handoff", None), dict)

    def _recheck_pending_handoff(self):
        "ZH: 用户点击“重新检测/重试撤回”：撤回中重试取消写入并核对启动器确认（确认前保持 withdrawing）；普通待确认则做一次就绪核对；成功/失败/取消按同一安全规则处理。 EN: User Re-check/retry withdrawal: while withdrawing retry cancel writes and verify launcher confirmation (stay withdrawing until confirmed); while normally pending run one readiness check; ready/failed/cancelled follow the same safe rules."
        pending = getattr(self, "_pending_handoff", None)
        if not isinstance(pending, dict):
            return self._retry_handoff_notice()
        if pending.get("cancel_requested"):
            try:
                self._start_pending_withdraw(str(pending.get("cancel_reason") or "user_cancel"))
            except Exception:
                pass
            return self._poll_handoff_confirmation()
        res = self._poll_handoff_confirmation()
        if res == "pending":
            info = dict(pending.get("info") or {})
            plan = dict(pending.get("plan") or {})
            reason = str(pending.get("reason") or "pending")
            pending["slow_notified"] = True
            msg = self._handoff_outcome_message("confirming_slow")
            detail = self._handoff_outcome_detail("confirming_slow", info, slow=True, reason=reason)
            self._last_handoff_outcome = "confirming_slow"
            self._last_handoff_outcome_message = msg
            self._update_handoff_state = "confirming_slow"
            self._update_handoff_notice_text = msg
            self._present_handoff_notice("confirming_slow", msg, detail=detail, plan=plan, slow=True)
        return res
    def _retry_handoff_notice(self):
        "ZH: 从已取消/准备/普通提示安全重试同一已验证计划；若旧启动器仍存活，启动器只返回 preparing/reused，不并发启动第二份。 EN: Safely retry the same verified plan from a cancelled/preparing/ordinary notice; if an old launcher is still alive the launcher only returns preparing/reused and never spawns a second copy."
        if getattr(self, "_pending_handoff", None) is not None:
            return False
        if getattr(self, "_install_exit_in_progress", False) or getattr(self, "_install_exit_active", False):
            return False
        plan = getattr(self, "_last_handoff_plan", None)
        if not isinstance(plan, dict) or not plan.get("installer_path"):
            return False
        try:
            return bool(self._begin_install_exit(dict(plan)))
        except Exception as exc:
            try:
                self._log("ERROR", _tr("ui.update.title"), "retry handoff failed: " + type(exc).__name__ + ": " + str(exc))
            except Exception:
                pass
            return False

    def _abort_install_exit(self, message: str, *, show_dialog: bool = True, handoff_state: str = "idle", notice: str = ""):
        "ZH: 中止退出并安装：撤销锁定与冻结、恢复入口、记录原因并显示可见错误；不关闭软件也不启动安装器。 EN: Abort exit-and-install: release lock and frozen state, restore entries, log the reason and show a visible error without closing the app or starting the installer."
        self._install_exit_in_progress = False
        self._install_exit_active = False
        self._install_exit_plan = None
        self._pending_update_exit = None
        self._install_confirm_prompting = False
        self._update_handoff_state = str(handoff_state or "idle")
        self._update_handoff_notice_text = str(notice or "")
        self._update_close_prompting = False
        self._accepted_close_request = None
        self._update_close_invalidated = None
        self._update_close_active_dialog = None
        self._update_close_received_at = None
        self._update_close_deadline = None
        self._update_close_confirm_deadline = None
        self._update_close_timed_out = False
        self._set_update_lock(False)
        try:
            self._refresh_software_chip()
            self._refresh_top(self._current_board())
            self.refresh()
        except Exception:
            pass
        try:
            bg = getattr(self, "update_background", None)
            if bg is not None:
                if hasattr(bg, "clear_handoff_notice"):
                    bg.clear_handoff_notice(render=False)
                if hasattr(bg, "refresh_handoff_view"):
                    bg.refresh_handoff_view()
        except Exception:
            pass
        if show_dialog:
            self._show_install_error(message)

    def _persist_exit_state(self):
        "ZH: 两条退出路径共用的持久化步骤：写工作区、几何与设备选择并 sync，随后显式检查写入异常与 QSettings.status；失败返回 (False, 说明)，成功返回 (True, "")。 EN: Shared persistence step for both exit paths: write workspace, geometry and selected board, sync, then explicitly check write errors and QSettings.status; returns (False, detail) on failure and (True, "") on success."
        try:
            self.settings.setValue("workspace/state", json.dumps(self._workspace_model.snapshot(), ensure_ascii=False))
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.setValue("ui/selected_board_key", self.selected_key or "")
            self.settings.sync()
            status = self.settings.status()
            try:
                no_error = QSettings.NoError
            except Exception:
                no_error = None
            if no_error is None:
                try:
                    no_error = QSettings.Status.NoError
                except Exception:
                    no_error = 0
            if status != no_error:
                return False, "QSettings status: " + str(status)
            return True, ""
        except Exception as exc:
            return False, type(exc).__name__ + ": " + str(exc)

    def _exit_failure_message(self, status, detail=""):
        "ZH: 把公共退出流程状态映射为可见的中英文原因。 EN: Map shared exit status to a visible bilingual reason."
        suffix = (" — " + str(detail)) if detail else ""
        if status == "target_changed":
            return _tr("ui.update.exit.blocked_target_changed") + suffix
        if status == "firmware_busy":
            return _tr("ui.update.exit.blocked_firmware") + suffix
        if status == "unconfirmed":
            return _tr("ui.update.exit.blocked_stop_unconfirmed", _0=str(detail or "?"))
        if status in ("stop_timeout", "timeout"):
            return _tr("ui.update.exit.blocked_stop_timeout", _0=str(detail or _tr("ui.update.close_request.reason.timeout")))
        if status == "stop_failed":
            return _tr("ui.update.exit.blocked_stop_failed", _0=str(detail or "?"))
        if status == "save_failed":
            return _tr("ui.update.exit.blocked_recording_save", _0=str(detail or "?"))
        if status == "settings_save":
            return _tr("ui.update.exit.blocked_settings_save", _0=str(detail or "?"))
        return _tr("ui.update.exit.blocked_target_changed") + suffix

    @staticmethod
    def _external_decline_reason(status):
        "ZH: 公共退出流程失败状态 → 安装器回执原因。 EN: Map shared exit failure status to an installer ack reason."
        return {"target_changed": "target_changed", "firmware_busy": "firmware_busy",
                "timeout": "timeout", "stop_timeout": "timeout",
                "unconfirmed": "device_busy", "stop_failed": "device_busy",
                "save_failed": "save_failed", "settings_save": "save_failed"}.get(status, "device_busy")

    def _wait_for_exit_release(self, frozen, timeout_s, *, deadline=None):
        "ZH: 处理事件并等待已冻结目标停止与录制落盘；每轮复核目标、固件与总时限。不强制杀进程/线程、不删记录。返回 (状态, 说明)。 EN: Process events while waiting for frozen targets to stop and recordings to flush; recheck targets, firmware and overall deadline every iteration. Never kills processes/threads or deletes records. Returns (status, detail)."
        stop_deadline = time.monotonic() + float(timeout_s)
        while True:
            try:
                QApplication.processEvents()
            except Exception:
                pass
            now = time.monotonic()
            still_ok, why, why_detail = self._external_close_guard()
            if not still_ok:
                return "request_invalid", why
            if deadline is not None and now >= deadline:
                return "timeout", ""
            valid, detail = self._exit_targets_valid(frozen, "stopping")
            if not valid:
                return "target_changed", detail
            busy, fw_detail = self._firmware_busy()
            if busy:
                return "firmware_busy", fw_detail
            active = self._exit_active_entries()
            unconf = [e["name"] for e in active if e.get("state") == "stop_unconfirmed"]
            if unconf:
                return "unconfirmed", ", ".join(unconf)
            pending_recs = []
            for key, rw in (frozen.get("recorders") or {}).items():
                if rw is None:
                    continue
                if not self._recorder_finished(rw):
                    err = getattr(rw, "error", None)
                    if not err:
                        pending_recs.append(str(key))
            if not active and not pending_recs:
                break
            if now >= stop_deadline:
                names = [str(e.get("name") or e.get("key")) for e in active] + pending_recs
                return "timeout", ", ".join(names)
            time.sleep(0.01)
        still_ok, why, why_detail = self._external_close_guard()
        if not still_ok:
            return "request_invalid", why
        try:
            if any_csv_export_running():
                return "save_failed", _tr("ui.csv.status.close_blocked")
        except Exception:
            pass
        valid, detail = self._exit_targets_valid(frozen, "post")
        if not valid:
            return "target_changed", detail
        busy, fw_detail = self._firmware_busy()
        if busy:
            return "firmware_busy", fw_detail
        bad = []
        for key, rw in (frozen.get("recorders") or {}).items():
            if rw is None:
                continue
            err = getattr(rw, "error", None)
            overflow = bool(getattr(rw, "overflow", False))
            man = getattr(rw, "manifest", None)
            integ = man.get("integrity") if isinstance(man, dict) else None
            if err or overflow or not self._recorder_finished(rw) or (isinstance(integ, dict) and integ and not integ.get("ok", False)):
                bad.append(str(key))
        if bad:
            return "save_failed", ", ".join(bad)
        # ZH: 录制/待保存草稿存在时，安装/更新退出不得替用户保存、放弃或绕过确认。 EN: Active or pending recording drafts block install/update exit; it never saves, discards or bypasses the user's choice.
        try:
            pend = self._pending_draft_infos()
            if getattr(self, "_active_recording_drafts", None) or pend:
                names = [str(getattr(d, "label", "") or getattr(d, "draft_id", "")) for d in pend]
                if self._active_recording_drafts:
                    names.append(_tr("ui.rec.save.staging"))
                return "save_failed", ", ".join([n for n in names if n]) or _tr("ui.rec.pending_title")
        except Exception:
            pass
        return "ok", ""

    def _stop_and_wait_targets(self, frozen, *, deadline=None):
        "ZH: 按冻结目标逐个发出 STOP（每次前复核），等待停止与录制真实落盘；任何漂移/固件忙/停止失败/超时立即返回。 EN: Issue STOP for frozen targets one by one with checks before each, then wait for real stop and recorder flush; any drift, firmware busy, stop failure or timeout returns immediately."
        still_ok, why, why_detail = self._external_close_guard()
        if not still_ok:
            return "request_invalid", why
        valid, detail = self._exit_targets_valid(frozen, "pre")
        if not valid:
            return "target_changed", detail
        busy, fw_detail = self._firmware_busy()
        if busy:
            return "firmware_busy", fw_detail
        if deadline is not None and time.monotonic() >= deadline:
            return "timeout", ""
        unconf = [e["name"] for e in self._exit_active_entries() if e.get("state") == "stop_unconfirmed"]
        if unconf:
            return "unconfirmed", ", ".join(unconf)
        problems = []
        for e in list(frozen.get("entries") or []):
            still_ok, why, why_detail = self._external_close_guard()
            if not still_ok:
                return "request_invalid", why
            valid, detail = self._exit_targets_valid(frozen, "stopping")
            if not valid:
                return "target_changed", detail
            busy, fw_detail = self._firmware_busy()
            if busy:
                return "firmware_busy", fw_detail
            if deadline is not None and time.monotonic() >= deadline:
                return "timeout", ""
            unconf_now = [x["name"] for x in self._exit_active_entries() if x.get("state") == "stop_unconfirmed"]
            if unconf_now:
                return "unconfirmed", ", ".join(unconf_now)
            key = e["key"]
            b = self.engine.boards.get(key)
            if b is None:
                return "target_changed", "board missing: " + str(key)
            s = getattr(b, "session", None)
            need_stop = (s is not None and getattr(s, "active", False)) or b.state == "starting" or getattr(b, "recorder", None) is not None
            if need_stop and b.state != "stopping":
                try:
                    ok, msg = self.engine.stop_capture(key)
                except Exception as exc:
                    ok, msg = False, str(exc)
                if not ok:
                    b2 = self.engine.boards.get(key)
                    s2 = getattr(b2, "session", None) if b2 is not None else None
                    still_busy = bool((s2 is not None and getattr(s2, "active", False)) or getattr(b2, "recorder", None) is not None or getattr(b2, "state", "") == "starting")
                    if still_busy:
                        problems.append(str(e.get("name") or key) + ": " + str(msg))
        if problems:
            return "stop_failed", "; ".join(problems)
        return self._wait_for_exit_release(frozen, getattr(self, "_exit_stop_timeout", 8.0), deadline=deadline)

    def _commit_exit_targets(self, frozen, *, deadline=None):
        "ZH: 两条入口共用的提交前步骤：停止/落盘 → 复核固件与目标 → 持久化一次 → 再复核固件/目标/总时限/活动项。返回 (状态, 说明)。 EN: Shared pre-commit steps for both entries: stop/flush → recheck firmware and targets → persist once → recheck firmware/targets/deadline/activity. Returns (status, detail)."
        still_ok, why, why_detail = self._external_close_guard()
        if not still_ok:
            return "request_invalid", why
        status, detail = self._stop_and_wait_targets(frozen, deadline=deadline)
        if status != "ok":
            return status, detail
        busy, fw_detail = self._firmware_busy()
        if busy:
            return "firmware_busy", fw_detail
        valid, detail = self._exit_targets_valid(frozen, "post")
        if not valid:
            return "target_changed", detail
        if deadline is not None and time.monotonic() >= deadline:
            return "timeout", ""
        still_ok, why, why_detail = self._external_close_guard()
        if not still_ok:
            return "request_invalid", why
        ok, detail = self._persist_exit_state()
        if not ok:
            return "settings_save", detail
        busy, fw_detail = self._firmware_busy()
        if busy:
            return "firmware_busy", fw_detail
        valid, detail = self._exit_targets_valid(frozen, "post")
        if not valid:
            return "target_changed", detail
        if deadline is not None and time.monotonic() >= deadline:
            return "timeout", ""
        still_ok, why, why_detail = self._external_close_guard()
        if not still_ok:
            return "request_invalid", why
        active = self._exit_active_entries()
        if active:
            names = ", ".join(str(e.get("name") or e.get("key") or "?") for e in active)
            return "target_changed", "active targets after save: " + names
        return "ok", ""

    def _begin_install_exit(self, plan):
        "ZH: 用户确认后受控退出并交接安装：复核资产/版本 → 使用确认时冻结的目标（直接调用则即时冻结）→ 固件/目标/版本校验 → 锁定新操作 → 停止/落盘 → 持久化一次 → 再校验 → 启动独立启动器 → 关闭窗口。失败保留软件并给出可见原因。 EN: Controlled exit and installer handoff after confirmation: re-verify asset/version → use targets frozen at confirmation (or freeze now on direct call) → validate firmware/targets/version → lock new actions → stop/flush → persist once → recheck → start independent launcher → close window. Failures keep the app open with a visible reason."
        if self._install_exit_in_progress or self._install_exit_active:
            return False
        pending = self._pending_update_exit
        self._pending_update_exit = None
        try:
            fresh = self._verify_update_plan(plan)
        except Exception as exc:
            self._show_install_error(_tr("ui.update.install_recheck_failed", _0=str(exc)))
            return False
        current_v = str(getattr(self.software, "host_version", APP_VERSION))
        if str(fresh.get("current_version", current_v)) != current_v:
            self._show_install_error(_tr("ui.update.exit.version_changed"))
            return False
        ident = str(fresh.get("identity") or fresh.get("asset_sha256") or "")
        if pending is not None:
            if str(pending.get("identity") or "") != ident:
                self._abort_install_exit(_tr("ui.update.exit.blocked_target_changed"))
                return False
            frozen = {"snapshot": pending.get("snapshot") or {},
                      "entries": list(pending.get("entries") or []),
                      "recorders": dict(pending.get("recorders") or {})}
        else:
            frozen = self._freeze_exit_targets()
        busy, fw_detail = self._firmware_busy()
        if busy:
            self._abort_install_exit(self._exit_failure_message("firmware_busy", fw_detail))
            return False
        valid, detail = self._exit_targets_valid(frozen, "pre")
        if not valid:
            self._abort_install_exit(self._exit_failure_message("target_changed", detail))
            return False
        unconf = [e["name"] for e in self._exit_active_entries() if e.get("state") == "stop_unconfirmed"]
        if unconf:
            self._abort_install_exit(_tr("ui.update.exit.blocked_stop_unconfirmed", _0=", ".join(unconf)))
            return False
        self._install_exit_plan = fresh
        self._update_handoff_state = "pending"
        self._update_handoff_notice_text = ""
        self._set_update_lock(True)
        try:
            self.sb_update.setText(_tr("ui.update.exit.pending"))
        except Exception:
            pass
        try:
            status, detail = self._commit_exit_targets(frozen, deadline=None)
        except Exception as exc:
            self._abort_install_exit(_tr("ui.update.exit.launch_failed", _0=str(exc)))
            return False
        if status != "ok":
            self._abort_install_exit(self._exit_failure_message(status, detail))
            return False
        current_now = str(getattr(self.software, "host_version", APP_VERSION))
        if str(fresh.get("current_version", current_now)) != current_now:
            self._abort_install_exit(_tr("ui.update.exit.version_changed"))
            return False
        self._last_handoff_info = None
        self._last_handoff_outcome = ""
        self._last_handoff_outcome_message = ""
        self._last_handoff_plan = dict(fresh)
        self._update_handoff_state = "handoff"
        try:
            info = self._launch_update_handoff(fresh)
        except Exception as exc:
            code = str(getattr(exc, "code", "") or "")
            if self._is_handoff_conflict_error(exc):
                resolved = self._resolve_update_handoff_block(exc, fresh)
                if resolved == "retry_ok":
                    retry_info = getattr(self, "_last_handoff_info", None)
                    if isinstance(retry_info, dict) and self._handoff_outcome(retry_info) == "started":
                        # ZH: 只有重新检测后由本窗口实际完成并确认的交接才允许退出一次。 EN: Only a handoff actually completed and confirmed by this window after Re-check permits one exit.
                        self._last_handoff_outcome = "started"
                        self._install_exit_active = True
                        try:
                            self._log("INFO", _tr("ui.update.title"), _tr("ui.update.handoff.retrying"))
                        except Exception:
                            pass
                        QTimer.singleShot(0, self._close_for_update)
                        return True
                    # ZH: 重试未提供已确认启动证据（例如旧替身只返回 retry_ok）时不得退出。 EN: A retry without confirmed-start evidence (e.g. an old stub returning only retry_ok) must not exit.
                    resolved = self._handoff_outcome(retry_info)
                if resolved == "confirming":
                    retry_info = getattr(self, "_last_handoff_info", None)
                    if isinstance(retry_info, dict) and self._handoff_outcome(retry_info) == "confirming":
                        return bool(self._enter_pending_handoff(retry_info, fresh))
                    resolved = "failed"
                if resolved == "blocked":
                    msg = str(getattr(self, "_last_handoff_outcome_message", "") or "")
                    if not msg:
                        msg = self._handoff_localized_message(exc, self._update_handoff_inspection(fresh, exc))
                    self._last_handoff_outcome = "blocked"
                    self._update_handoff_notice_text = msg
                    self._abort_install_exit(msg, show_dialog=False, handoff_state="blocked", notice=msg)
                    try:
                        self._log("ERROR", _tr("ui.update.title"), "handoff blocked: " + code + " :: " + str(getattr(exc, "detail", "") or getattr(exc, "message", "") or exc))
                    except Exception:
                        pass
                    return False
                if resolved in ("reused", "preparing"):
                    msg = str(getattr(self, "_last_handoff_outcome_message", "") or "") or self._handoff_outcome_message(resolved)
                    self._present_handoff_result_notice(resolved, msg, fresh, info=getattr(self, "_last_handoff_info", None))
                    return False
                if resolved == "cancelled":
                    self._present_cancelled_notice(fresh, info=getattr(self, "_last_handoff_info", None))
                    return False
                if resolved not in ("previous_failed", "failed"):
                    resolved = "failed"
                msg = str(getattr(self, "_last_handoff_outcome_message", "") or "") or self._handoff_outcome_message(resolved)
                self._last_handoff_outcome = resolved
                self._update_handoff_notice_text = msg
                self._abort_install_exit(msg, show_dialog=True, handoff_state=resolved, notice=msg)
                try:
                    self._log("ERROR", _tr("ui.update.title"),
                              "handoff after re-check did not start by this window: outcome=" + resolved + "; window kept")
                except Exception:
                    pass
                return False
            # ZH: 非交接冲突（如启动器创建失败、前次并发尝试失败/取消）按明确结果处理；失败保留窗口并提示，取消用非阻塞提示；绝不退出。 EN: Non-conflict failures (spawn failure, previously failed concurrent attempt) are explicit; failures keep the window with a reason, cancellation uses a non-blocking notice; never exit.
            if code in ("handoff_cancelled", "launcher_cancelled"):
                self._last_handoff_outcome = "cancelled"
                self._present_cancelled_notice(fresh)
                return False
            if code == "handoff_previous_failed":
                outcome = "previous_failed"
                msg = self._handoff_outcome_message(outcome)
            else:
                outcome = "failed"
                msg = _tr("ui.update.handoff.failed", _0=code or "launcher_failed")
            self._last_handoff_outcome = outcome
            self._last_handoff_outcome_message = msg
            self._update_handoff_notice_text = msg
            self._abort_install_exit(msg, show_dialog=True, handoff_state=outcome, notice=msg)
            try:
                self._log("ERROR", _tr("ui.update.title"), "launcher failed: " + code + " :: " + str(exc))
            except Exception:
                pass
            return False
        # ZH: 统一结果判定：只有确认 started 且 exit_allowed 非 False 才关闭窗口退出一次；confirming 进入异步待确认；复用/准备用非阻塞状态栏提示；失败/取消不退出。 EN: Unified outcome: only confirmed started with exit_allowed not False closes/exits once; confirming enters async pending; reuse/preparing use non-blocking status notices; failures/cancellation never exit.
        outcome = self._handoff_outcome(info)
        self._last_handoff_info = dict(info) if isinstance(info, dict) else None
        self._last_handoff_outcome = outcome
        if outcome == "confirming":
            return bool(self._enter_pending_handoff(info, fresh))
        if outcome in ("reused", "preparing"):
            msg = self._handoff_outcome_message(outcome, info)
            self._present_handoff_result_notice(outcome, msg, fresh, info=info)
            return False
        if outcome == "cancelled":
            self._present_cancelled_notice(fresh, info=info)
            return False
        if outcome != "started":
            msg = self._handoff_outcome_message(outcome, info)
            self._last_handoff_outcome_message = msg
            self._update_handoff_notice_text = msg
            self._abort_install_exit(msg, show_dialog=True, handoff_state=outcome, notice=msg)
            try:
                detail = ""
                if isinstance(info, dict):
                    detail = "status=%s launcher_pid=%s state_path=%s" % (
                        info.get("status"), info.get("launcher_pid"), info.get("state_path"))
                self._log("WARN", _tr("ui.update.title"),
                          "handoff result did not start by this window: outcome=" + outcome + "; window kept; " + detail)
            except Exception:
                pass
            return False
        # Defensive: explicit exit refusal or unconfirmed started marker must not authorise exit.
        if (not isinstance(info, dict) or info.get("started") is not True
                or info.get("exit_allowed") is False or info.get("pending_confirmation") is True):
            msg = self._handoff_outcome_message("preparing", info)
            self._last_handoff_outcome = "preparing"
            self._present_handoff_result_notice("preparing", msg, fresh, info=info)
            return False
        self._install_exit_active = True
        try:
            self._log("INFO", _tr("ui.update.title"), _tr("ui.update.exit.launcher_started"))
        except Exception:
            pass
        QTimer.singleShot(0, self._close_for_update)
        return True

    def _close_for_update(self):
        "ZH: 启动器拉起后关闭唯一主窗口，让原进程真正退出；不抢在 launcher 等待前强制退出。 EN: Close the main window after the launcher starts so this process truly exits; never force-exit before the launcher observes the PID exit."
        try:
            self.close()
        except Exception:
            pass

    def _ack_update_close_request(self, req, status: str, reason: str = "") -> bool:
        "ZH: 向安装器写回新协议 ack（waiting/exiting/declined）；exiting 只在安全收尾与持久化后写入，declined 必须带原因。 EN: Write new-protocol ack to the installer (waiting/exiting/declined); exiting only after safe shutdown and persistence, declined always with a reason."
        mod = self._handoff_module()
        fn = getattr(mod, "ack_close_request", None) if mod is not None else None
        if fn is None:
            return False
        kwargs = {"pid": os.getpid()}
        if self._update_close_app_dir:
            kwargs["app_dir"] = self._update_close_app_dir
        if self._update_close_target_dir:
            kwargs["target_app_dir"] = self._update_close_target_dir
        try:
            fn(req, status, reason, **kwargs)
            return True
        except Exception as exc:
            try:
                self._log("ERROR", _tr("ui.update.title"), "close ack failed: " + str(exc))
            except Exception:
                pass
            return False

    def _decline_external_close(self, req, reason: str, detail: str = ""):
        "ZH: 新协议拒绝退出：仅在本轮请求仍有效时写 declined+明确原因；若请求已撤销或被替换则转为失效处理，绝不向新请求写旧 declined。随后撤销锁定与冻结状态、显示原因并继续运行。 EN: Decline new-protocol close only while this round is still valid, writing declined with an explicit reason; if the request was withdrawn or replaced, switch to invalidation and never write an old declined into a new request. Then release lock/frozen state, show the reason and keep running."
        if getattr(self, "_accepted_close_request", None) is not None:
            still_ok, why, why_detail = self._external_close_guard()
            if not still_ok:
                self._invalidate_external_close(why, why_detail)
                return
        self._update_close_prompting = False
        self._pending_update_exit = None
        self._install_confirm_prompting = False
        self._install_exit_in_progress = False
        self._install_exit_active = False
        self._install_exit_plan = None
        self._accepted_close_request = None
        self._update_close_invalidated = None
        self._update_close_active_dialog = None
        self._update_close_received_at = None
        self._update_close_deadline = None
        self._update_close_confirm_deadline = None
        self._update_close_timed_out = False
        self._ack_update_close_request(req, "declined", reason)
        self._set_update_lock(False)
        try:
            self._refresh_software_chip()
            self._refresh_top(self._current_board())
            self.refresh()
        except Exception:
            pass
        known = ("recording", "device_busy", "save_failed", "user_cancelled", "capture_active", "firmware_busy", "target_changed", "timeout")
        reason_key = "ui.update.close_request.reason." + str(reason or "")
        reason_text = _tr(reason_key) if str(reason or "") in known else str(reason or detail or "?")
        if detail and str(reason or "") not in ("user_cancelled",):
            reason_text += (": " + str(detail)) if detail not in reason_text else ""
        self._show_install_error(_tr("ui.update.close_request.declined", _0=reason_text))

    def _bind_external_close_request(self, req):
        "ZH: 将当前外部请求绑定为一轮已受理请求，记录原始请求、规范化身份与本机轮次；后续确认、STOP、等待、保存和 exiting 只对这一轮有效。 EN: Bind the current external request as one accepted round, recording the original request, canonical identity and local round; confirmation, STOP, waiting, saving and exiting apply only to this round."
        mod = self._handoff_module()
        identity = None
        fn = getattr(mod, "close_request_identity", None) if mod is not None else None
        if fn is not None:
            try:
                identity = fn(req)
            except Exception:
                identity = None
        if not isinstance(identity, dict):
            identity = {"nonce": str((req or {}).get("nonce") or ""),
                        "target_app_dir": str((req or {}).get("target_app_dir") or ""),
                        "pid": (req or {}).get("pid"), "pids": list((req or {}).get("pids") or []),
                        "requested_utc": str((req or {}).get("requested_utc") or "")}
        self._accepted_close_request = {"request": dict(req or {}), "identity": identity,
                                        "nonce": str((req or {}).get("nonce") or ""),
                                        "bound_at": time.monotonic()}
        self._update_close_last_identity = identity
        return self._accepted_close_request

    def _accepted_external_close_state(self):
        "ZH: 专门核对已受理外部请求是否仍指向本轮：读取当前请求文件（不走首次受理/去重/8s 期限），比较 nonce、目标目录、本机 PID 与原始请求身份。返回 (状态, 说明, 当前请求)。 EN: Dedicated liveness check for the accepted external request: read the current request file (not the initial acceptance/dedupe/8s path) and compare nonce, target folder, own PID and original request identity. Returns (state, detail, current_request)."
        accepted = getattr(self, "_accepted_close_request", None)
        if not accepted:
            return "none", "", None
        mod = self._handoff_module()
        inspect_fn = getattr(mod, "inspect_close_request_current", None) if mod is not None else None
        identity_fn = getattr(mod, "close_request_identity", None) if mod is not None else None
        if inspect_fn is None or identity_fn is None:
            return "unavailable", "close request current-inspection API unavailable", None
        kw = {"pid": os.getpid()}
        if self._update_close_app_dir:
            kw["app_dir"] = self._update_close_app_dir
        target = self._update_close_target_dir
        if not target and hasattr(mod, "default_target_app_dir"):
            try:
                target = mod.default_target_app_dir()
            except Exception:
                target = None
        if target:
            kw["target_app_dir"] = target
        try:
            status, current = inspect_fn(**kw)
        except Exception as exc:
            return "invalid", type(exc).__name__ + ": " + str(exc), None
        if status != "valid" or not isinstance(current, dict):
            return str(status or "invalid"), "", None
        try:
            current_identity = identity_fn(current)
        except Exception as exc:
            return "invalid", str(exc), None
        if current_identity != accepted.get("identity"):
            return "replaced", "", current
        # ZH: 身份相等后再显式核对 nonce、目标目录与本机 PID，避免仅凭同名文件或摘要误判。 EN: After identity equality, explicitly recheck nonce, target folder and own PID so a same-named file or digest alone cannot validate the round.
        if str(current.get("nonce") or "").strip() != str(accepted.get("nonce") or "").strip():
            return "replaced", "", current
        if target and not mod.dirs_equal(current.get("target_app_dir"), target):
            return "foreign_target", "", current
        own_pid = os.getpid()
        pid0 = current.get("pid")
        pids = current.get("pids") or []
        if not (pid0 == 0 or own_pid == 0 or pid0 == own_pid or own_pid in pids or 0 in pids):
            return "other_pid", "", current
        return "valid", "", current

    @staticmethod
    def _external_invalidation_reason(state, detail=""):
        "ZH: 已受理请求失效状态 → 可见原因键。 EN: Accepted-request invalidation state to a visible reason key."
        return {"missing": "request_withdrawn", "foreign_target": "request_replaced",
                "other_pid": "request_replaced", "replaced": "request_replaced",
                "invalid": "request_invalid", "unavailable": "request_invalid"}.get(str(state or ""), "request_invalid")

    def _accepted_external_close_valid(self):
        "ZH: 已受理外部请求专用检查：返回 (是否仍有效, 原因键, 说明)；未受理外部请求时返回 (True, '', '')，因此不影响应用内更新路径。 EN: Dedicated check for an accepted external request: returns (still_valid, reason_key, detail); with no accepted external request it returns (True, '', ''), so the in-app update path is unaffected."
        accepted = getattr(self, "_accepted_close_request", None)
        if not accepted:
            return True, "", ""
        state, detail, _current = self._accepted_external_close_state()
        if state in ("valid", "none"):
            return True, "", ""
        return False, self._external_invalidation_reason(state, detail), detail

    def _mark_external_close_invalid(self, reason, detail=""):
        "ZH: 记录失效原因并自动撤下仍打开的旧确认框；不写任何回执、不停止目标。 EN: Record the invalidation reason and auto-dismiss any open old confirmation dialog; writes no ack and stops no target."
        reason = str(reason or "request_invalid")
        if not self._update_close_invalidated:
            self._update_close_invalidated = reason
        dlg = getattr(self, "_update_close_active_dialog", None)
        if dlg is not None:
            try:
                dlg.reject()
            except Exception:
                try:
                    active = QApplication.activeModalWidget()
                    if active is not None:
                        active.reject()
                except Exception:
                    pass
        return reason

    def _external_close_guard(self):
        "ZH: 外部请求守卫：非本轮有效请求时标记失效并返回 (False, 原因键, 说明)；无已受理外部请求时返回 (True, '', '') 供内部路径复用。 EN: External-round guard: on an invalid accepted round it marks invalidation and returns (False, reason_key, detail); with no accepted external request it returns (True, '', '') so internal paths can reuse it."
        ok, reason, detail = self._accepted_external_close_valid()
        if ok:
            return True, "", ""
        self._mark_external_close_invalid(reason, detail)
        return False, reason, detail

    def _invalidate_external_close(self, reason=None, detail=""):
        "ZH: 旧确认失效：不写任何旧回执（waiting/exiting/declined 均不写），清除绑定与锁，保留窗口与仍在运行的目标（已停止的不重启、剩余的不再 STOP），显示原因。 EN: Invalidate an old confirmation: write no old ack of any kind, clear binding/lock, keep the window and still-running targets (stopped targets are not restarted and remaining ones receive no STOP), and show the reason."
        reason = str(reason or self._update_close_invalidated or "request_invalid")
        accepted = getattr(self, "_accepted_close_request", None)
        if accepted is not None:
            mod = self._handoff_module()
            clear_fn = getattr(mod, "clear_close_ack_for_round", None) if mod is not None else None
            if clear_fn is not None:
                try:
                    kw = {"app_dir": self._update_close_app_dir} if self._update_close_app_dir else {}
                    clear_fn(accepted.get("request") or {}, **kw)
                except Exception:
                    pass
        self._accepted_close_request = None
        self._update_close_invalidated = None
        self._update_close_active_dialog = None
        self._update_close_prompting = False
        self._pending_update_exit = None
        self._install_confirm_prompting = False
        self._install_exit_in_progress = False
        self._install_exit_active = False
        self._install_exit_plan = None
        self._update_close_received_at = None
        self._update_close_deadline = None
        self._update_close_confirm_deadline = None
        self._update_close_timed_out = False
        self._set_update_lock(False)
        try:
            self._refresh_software_chip()
            self._refresh_top(self._current_board())
            self.refresh()
        except Exception:
            pass
        known = ("request_withdrawn", "request_replaced", "request_invalid", "target_changed")
        reason_key = "ui.update.close_request.reason." + str(reason)
        reason_text = _tr(reason_key) if str(reason) in known else str(reason)
        if detail and str(detail) not in reason_text:
            reason_text += ": " + str(detail)
        try:
            self._log("WARN", _tr("ui.update.close_request.title"), _tr("ui.update.close_request.invalidated", _0=reason_text))
        except Exception:
            pass
        self._show_install_error(_tr("ui.update.close_request.invalidated", _0=reason_text))

    def _poll_update_close_request(self):
        "ZH: 500ms 轮询：已受理外部轮次只做有效性监督（失效即记录并自动撤下旧弹窗，不写任何回执）；未受理时按目标目录、自身 PID、8s 新鲜度与请求身份去重受理新请求。内部确认/交接或已完成退出时不抢占。 EN: 500ms poll: an accepted external round is only monitored for validity (invalidation is recorded and the old dialog auto-dismissed with no ack); otherwise a new request is accepted using target folder, own PID, 8s freshness and request-identity dedupe. Never pre-empts an internal confirmation/handoff or a finished exit."
        if self._closed:
            return
        if getattr(self, "_install_confirm_prompting", False) or getattr(self, "_pending_update_exit", None) is not None:
            return
        accepted = getattr(self, "_accepted_close_request", None)
        if accepted is not None or self._update_close_prompting:
            # ZH: 已受理轮次只监督有效性，绝不在这里改写回执或受理另一轮。 EN: An accepted round is only monitored here; never rewrite an ack or accept another round from this branch.
            if self._update_close_prompting or self._install_exit_in_progress:
                self._external_close_guard()
            return
        if self._install_exit_in_progress or self._install_exit_active:
            return
        mod = self._handoff_module()
        fn = getattr(mod, "read_close_request", None) if mod is not None else None
        if fn is None:
            return
        kw = {"pid": os.getpid(), "max_age_seconds": float(getattr(self, "_update_close_request_max_age", 8.0))}
        if self._update_close_app_dir:
            kw["app_dir"] = self._update_close_app_dir
        try:
            if self._update_close_target_dir:
                kw["target_app_dir"] = self._update_close_target_dir
            elif hasattr(mod, "default_target_app_dir"):
                kw["target_app_dir"] = mod.default_target_app_dir()
            req = fn(**kw)
        except Exception:
            return
        if not isinstance(req, dict):
            return
        nonce = str(req.get("nonce") or "")
        if not nonce:
            return
        identity = None
        id_fn = getattr(mod, "close_request_identity", None)
        if id_fn is not None:
            try:
                identity = id_fn(req)
            except Exception:
                identity = None
        last_identity = getattr(self, "_update_close_last_identity", None)
        if identity is not None and last_identity is not None and identity == last_identity:
            return
        if identity is None and nonce == self._update_close_nonce:
            return
        self._update_close_nonce = nonce
        self._update_close_invalidated = None
        self._bind_external_close_request(req)
        self._update_close_prompting = True
        self._update_close_received_at = time.monotonic()
        self._update_close_timed_out = False
        QTimer.singleShot(0, lambda r=dict(req): self._handle_update_close_request(r))

    def _handle_update_close_request(self, req):
        "ZH: 处理安装器关闭请求：绑定本轮请求，先查固件与冻结目标并立即写 waiting；确认框与后续 STOP/等待/保存/exiting 均绑定该轮；确认返回、每个 STOP 前、等待期间、保存前后与提交 exiting 前核对请求是否仍有效。失效时只提示原因、解除锁、保留窗口与仍在运行的目标，不写任何旧回执；有效成功才持久化并写 exiting，其余有效失败写明确 declined。 EN: Handle an installer close request: bind this round, check firmware and freeze targets, write waiting immediately; bind dialog and later STOP/wait/save/exiting to this round; validate current request at confirmation return, before every STOP, during wait, around save and before writing exiting. On invalidation show the reason, release the lock and keep the window and still-running targets without writing any old ack; only a valid success persists and writes exiting, while other valid failures write an explicit declined."
        mod = self._handoff_module()
        nonce = str(req.get("nonce") or "") if isinstance(req, dict) else ""
        if not nonce or self._closed or self._install_exit_in_progress or self._install_exit_active or getattr(self, "_install_confirm_prompting", False):
            self._update_close_prompting = False
            self._update_close_received_at = None
            self._accepted_close_request = None
            self._update_close_last_identity = None
            self._update_close_invalidated = None
            self._update_close_active_dialog = None
            return
        if getattr(self, "_accepted_close_request", None) is None:
            self._bind_external_close_request(req)
        if self._update_close_invalidated:
            self._invalidate_external_close(self._update_close_invalidated)
            return
        still_ok, why, why_detail = self._external_close_guard()
        if not still_ok:
            self._invalidate_external_close(why, why_detail)
            return
        if self._update_close_received_at is None:
            self._update_close_received_at = time.monotonic()
        start = self._update_close_received_at
        confirm_timeout = float(getattr(self, "_update_close_confirm_timeout", 35.0))
        total_timeout = float(getattr(self, "_update_close_total_timeout", 43.0))
        self._update_close_deadline = start + total_timeout
        self._update_close_confirm_deadline = start + confirm_timeout
        self._update_close_timed_out = False
        deadline = self._update_close_deadline
        def expired():
            return deadline is not None and time.monotonic() >= deadline
        try:
            # ZH: 收到请求即校验固件忙；忙时直接拒绝，不开确认框、不写 waiting 承诺。 EN: Check firmware busy on receipt; when busy decline directly without promising waiting or opening a dialog.
            busy, fw_detail = self._firmware_busy()
            if busy:
                self._decline_external_close(req, "firmware_busy", fw_detail)
                return
            if expired():
                self._decline_external_close(req, "timeout", "")
                return
            frozen = self._freeze_exit_targets()
            entries = list(frozen.get("entries") or [])
            unconf0 = [e["name"] for e in entries if e.get("state") == "stop_unconfirmed"]
            if unconf0:
                self._decline_external_close(req, "device_busy", ", ".join(unconf0))
                return
            # ZH: 在任何弹窗/等待前立即写 waiting，安装器据此继续有界等待而不是判为旧版。 EN: Write waiting before any dialog/wait so the installer continues a bounded wait instead of classifying legacy.
            if not self._ack_update_close_request(req, "waiting", ""):
                self._decline_external_close(req, "save_failed", "waiting ack write failed")
                return
            if entries:
                if expired():
                    self._decline_external_close(req, "timeout", "")
                    return
                labels = []
                for e in entries:
                    label = str(e.get("name") or e.get("key") or "?")
                    if e.get("recording"):
                        label += " · " + _tr("ui.update.recording_tag")
                    labels.append(label)
                warning = _tr("ui.update.install_ready.active", _0=", ".join(labels))
                dlg = UpdateReadyDialog(self, title=_tr("ui.update.close_request.title"),
                                        body=_tr("ui.update.close_request.body"), active_warning=warning,
                                        install_label=_tr("ui.update.close_request.exit"),
                                        later_label=_tr("ui.update.close_request.cancel"), show_folder=False)
                self._update_close_timed_out = False
                timer = QTimer(self)
                timer.setSingleShot(True)
                def _timeout_confirm(d=dlg):
                    self._update_close_timed_out = True
                    try:
                        d.reject()
                    except Exception:
                        try:
                            active = QApplication.activeModalWidget()
                            if active is not None:
                                active.reject()
                        except Exception:
                            pass
                timer.timeout.connect(_timeout_confirm)
                limit = min(x for x in (self._update_close_confirm_deadline, deadline) if x is not None)
                remaining = limit - time.monotonic()
                if remaining <= 0:
                    self._update_close_timed_out = True
                    try:
                        dlg.deleteLater()
                    except Exception:
                        pass
                    self._decline_external_close(req, "timeout", "")
                    return
                timer.start(max(1, int(remaining * 1000)))
                self._update_close_active_dialog = dlg
                try:
                    dlg.exec()
                    choice = str(getattr(dlg, "choice", "later") or "later")
                finally:
                    self._update_close_active_dialog = None
                    try:
                        timer.stop()
                    except Exception:
                        pass
                    try:
                        timer.deleteLater()
                    except Exception:
                        pass
                    try:
                        dlg.deleteLater()
                    except Exception:
                        pass
                # ZH: 先判断请求是否已失效：失效弹窗（自动撤下或用户点击）不得写旧 declined/timeout，也不得继续 STOP。 EN: Check invalidation first: a dialog dismissed automatically or clicked after withdrawal must not write an old declined/timeout or proceed to STOP.
                if self._update_close_invalidated:
                    self._invalidate_external_close(self._update_close_invalidated)
                    return
                still_ok, why, why_detail = self._external_close_guard()
                if not still_ok:
                    self._invalidate_external_close(why, why_detail)
                    return
                # ZH: 即使关闭确认框阻塞事件循环未触发定时器，只要返回时已超过确认时限（允许 0.25s 正常点击延迟），仍按超时拒绝。 EN: Even if a blocking dialog prevented the timer from firing, return past the confirmation limit (0.25s normal-click tolerance) still counts as timeout.
                finished_late = (self._update_close_confirm_deadline is not None and
                                 time.monotonic() > self._update_close_confirm_deadline + 0.25)
                if self._update_close_timed_out or finished_late:
                    self._decline_external_close(req, "timeout", "")
                    return
                if choice != "install":
                    self._decline_external_close(req, "user_cancelled", "")
                    return
            # ZH: 用户确认后（或空闲请求）、发任何 STOP 前再次核对已受理请求、时限、固件、冻结快照与未确认停止。 EN: After confirmation (or for an idle request), before any STOP, recheck the accepted request, deadline, firmware, frozen snapshot and unconfirmed stops.
            if self._update_close_invalidated:
                self._invalidate_external_close(self._update_close_invalidated)
                return
            still_ok, why, why_detail = self._external_close_guard()
            if not still_ok:
                self._invalidate_external_close(why, why_detail)
                return
            if expired():
                self._decline_external_close(req, "timeout", "")
                return
            busy, fw_detail = self._firmware_busy()
            if busy:
                self._decline_external_close(req, "firmware_busy", fw_detail)
                return
            valid, detail = self._exit_targets_valid(frozen, "pre")
            if not valid:
                self._decline_external_close(req, "target_changed", detail)
                return
            unconf = [e["name"] for e in self._exit_active_entries() if e.get("state") == "stop_unconfirmed"]
            if unconf:
                self._decline_external_close(req, "device_busy", ", ".join(unconf))
                return
            self._set_update_lock(True)
            try:
                self.sb_update.setText(_tr("ui.update.exit.pending"))
            except Exception:
                pass
        except Exception as exc:
            if self._update_close_invalidated:
                self._invalidate_external_close(self._update_close_invalidated)
            else:
                self._decline_external_close(req, "save_failed", str(exc))
            return
        try:
            status, detail = self._commit_exit_targets(frozen, deadline=deadline)
        except Exception as exc:
            if self._update_close_invalidated:
                self._invalidate_external_close(self._update_close_invalidated)
            else:
                self._decline_external_close(req, "save_failed", str(exc))
            return
        if status == "request_invalid" or self._update_close_invalidated:
            self._invalidate_external_close(self._update_close_invalidated or "request_invalid")
            return
        if status != "ok":
            self._decline_external_close(req, self._external_decline_reason(status), detail)
            return
        if expired():
            self._decline_external_close(req, "timeout", "")
            return
        still_ok, why, why_detail = self._external_close_guard()
        if not still_ok:
            self._invalidate_external_close(why, why_detail)
            return
        try:
            ack_ok = self._ack_update_close_request(req, "exiting", "")
        except Exception:
            ack_ok = False
        if not ack_ok:
            self._decline_external_close(req, "save_failed", "exiting ack write failed")
            return
        self._install_exit_active = True
        self._update_close_prompting = False
        self._accepted_close_request = None
        self._update_close_invalidated = None
        self._update_close_active_dialog = None
        self._update_close_received_at = None
        self._update_close_deadline = None
        self._update_close_confirm_deadline = None
        self._update_close_timed_out = False
        try:
            self._log("INFO", _tr("ui.update.title"), _tr("ui.update.close_request.title"))
        except Exception:
            pass
        QTimer.singleShot(0, self._close_for_update)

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
        # ZH: 启动器尚未就绪/待确认或正在撤回时关闭窗口：发起/续接统一撤回（独立取消信号 + 短写入，不杀进程、不删锁）；仅当启动器确认撤回（或已确认启动）才允许关闭，撤回未确认时保持窗口并显示 withdrawing/withdrawing_slow。 EN: Closing while readiness is pending or withdrawal is in progress: start/continue unified withdrawal (independent cancel signal + short writes; never kill or delete locks); only close when the launcher confirms withdrawal (or installer start is confirmed); while unconfirmed keep the window and show withdrawing/withdrawing_slow.
        if (isinstance(getattr(self, "_pending_handoff", None), dict)
                and not getattr(self, "_install_exit_active", False)):
            ok = False
            try:
                ok = bool(self._cancel_pending_handoff(reason="window_close"))
            except Exception:
                ok = False
            if not ok:
                try:
                    e.ignore()
                except Exception:
                    pass
                try:
                    pending = self._pending_handoff or {}
                    if pending.get("cancel_requested"):
                        last_res = pending.get("last_cancel_result") if isinstance(pending.get("last_cancel_result"), dict) else {}
                        slow = self._update_handoff_state == "withdrawing_slow" or not bool(last_res.get("requested"))
                        self._present_withdraw_notice(pending, slow=slow)
                    else:
                        msg = _tr("ui.update.handoff.confirming_slow")
                        self._update_handoff_notice_text = msg
                        self._present_handoff_notice("confirming_slow", msg,
                                                     detail=_tr("ui.update.handoff.confirming_slow_detail"),
                                                     plan=pending.get("plan"), slow=True)
                except Exception:
                    pass
                return
        # ZH: 08：后台 CSV 导出仍在进行时先明确询问；确认取消导出并等待清理后再继续退出，避免半份文件。 EN: 08: ask explicitly when a background CSV export is running; only after confirmed cancel+wait cleanup do we continue exiting (never leave partial files).
        if (not getattr(self, "_closed", False) and not getattr(self, "_exit_confirm_in_progress", False)
                and not getattr(self, "_install_exit_active", False) and not getattr(self, "_update_close_prompting", False)):
            try:
                _csv_running = any_csv_export_running()
            except Exception:
                _csv_running = False
            if _csv_running:
                _box = QMessageBox(self)
                _box.setIcon(QMessageBox.Warning)
                _box.setWindowTitle(_tr("ui.csv.exit.title"))
                _box.setText(_tr("ui.csv.exit.body"))
                _cancel = _box.addButton(_tr("ui.csv.exit.cancel_export_quit"), QMessageBox.AcceptRole)
                _box.addButton(_tr("ui.csv.exit.stay"), QMessageBox.RejectRole)
                _box.exec()
                if _box.clickedButton() is not _cancel:
                    e.ignore()
                    return
                try:
                    cancel_all_csv_exports(5.0)
                except Exception:
                    pass
        # ZH: 正常退出时若有未保存/录制中草稿，先四选一；取消退出不停止采集/录制，也不发送 STOP。 EN: On normal exit with unsaved/recording drafts, ask the four-way choice first; cancelling never stops capture/recording or sends STOP.
        if (not getattr(self, "_closed", False)
                and not getattr(self, "_exit_confirm_in_progress", False)
                and not getattr(self, "_install_exit_active", False)
                and not getattr(self, "_install_exit_in_progress", False)
                and not getattr(self, "_update_close_prompting", False)):
            try:
                pending, active = self._exit_draft_summary()
            except Exception:
                pending, active = [], []
            if pending or active:
                self._exit_confirm_in_progress = True
                try:
                    action = self._ask_exit_drafts(pending, active)
                    handled = self._handle_exit_draft_action(action) if action != "cancel" else False
                    if not handled:
                        try:
                            self.refresh()
                        except Exception:
                            pass
                        e.ignore()
                        return
                finally:
                    self._exit_confirm_in_progress = False
        try:
            self.timer.stop()
        except Exception:
            pass
        try:
            if getattr(self, "update_background", None) is not None:
                self.update_background.shutdown()
        except Exception:
            pass
        try:
            if self._update_close_timer is not None:
                self._update_close_timer.stop()
        except Exception:
            pass
        # ZH: 10/10B/12：关闭时停止档案面板轮询并关闭只读子窗口；不发送 STOP、不改记录。 EN: stop profile-panel polling and close read-only child dialogs on exit; never send STOP or rewrite records.
        try:
            if hasattr(self, "sensor_profile_panel"):
                t = getattr(self.sensor_profile_panel, "_timer", None)
                if t is not None:
                    t.stop()
        except Exception:
            pass
        for _attr in ("_wiring_dialog", "_gesture_dialog", "_board_raw_dialog"):
            try:
                _d = getattr(self, _attr, None)
                if _d is not None:
                    _d.close()
            except Exception:
                pass
        try:
            if getattr(self, "_tutorial_hooks", None) is not None:
                ctrl = getattr(self._tutorial_hooks, "controller", None)
                if ctrl is not None:
                    try:
                        ctrl.force_close("exit")
                    except Exception:
                        pass
        except Exception:
            pass
        self._closed = True
        try:
            if getattr(self, "_mru_filter_installed", False):
                app = QApplication.instance()
                if app is not None:
                    app.removeEventFilter(self)
                self._mru_filter_installed = False
        except Exception:
            pass
        try:
            for key, cid in list(self._locked_boards.items()):
                self.components.release_lock(cid, key)
            self._locked_boards.clear()
        except Exception:
            pass
        try:
            if not getattr(self, "_install_exit_active", False):
                self.settings.setValue("geometry", self.saveGeometry())
                self.settings.sync()
        except Exception:
            pass
        try:
            self._close_recording_handle()
        except Exception:
            pass
        # ZH: 关窗绝不发布/丢弃草稿：先把仍在录制的草稿完整收尾为待保存/中断，重启后可继续保存。 EN: Closing never publishes or discards drafts: finalize any active recording as pending/interrupted so it can still be saved after restart.
        try:
            for _k in list(getattr(self, "_active_recording_drafts", {}).keys()):
                _b = self.engine.boards.get(_k)
                _abn = bool(_b is None or getattr(_b, "state", "") in ("disconnected", "lost"))
                self._finalize_active_recording(_k, show_panel=False, reason="window_close", abnormal=_abn)
        except Exception:
            pass
        try:
            self.engine.shutdown()
        except Exception:
            pass
        super().closeEvent(e)
    # ------------------------------------------------------------------ serial device dialog | ZH: ------------------------------------------------------------------ 串行设备对话框
    def _open_device_dialog(self):
        if self._exit_new_work_locked():
            return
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
            (_tr("msg.583686f8a947"), w._restore_default_layout),
            (_tr("ui.workspace.restore_closed"), w._reopen_closed_view),
            (_tr("ui.workspace.restore_session"), w._restore_last_session_workspace),
            (_tr("ui.board.welcome"), w._experience_offline),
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
            (_tr("ui.rec.menu.save"), w._save_recording_command),
            (_tr("ui.csv.menu"), w._open_csv_export),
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
        self._closed = False
        self._cache_probe = {"identity": None, "running": False, "result": None}
        self._effective_target = None
        self._result_context = None
        self._verified_plan = None
        self.verified_plan = None
        self.install_action = False
        self._prompting = False
        self._auto_prompt_pending = False
        self._auto_prompt_scheduled = False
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
        # ZH: 真实进度区：阶段、进度条、已收/总量/百分比与可选网速；无下载且无缓存核验时隐藏，避免挤压小窗主控件。
        # EN: Real progress area: phase, bar, received/total/percent and optional speed; hidden without a download or cache probe so small-window controls are not squeezed.
        self.progress_box = QWidget()
        pbox = QVBoxLayout(self.progress_box)
        pbox.setContentsMargins(0, 0, 0, 0)
        pbox.setSpacing(2)
        self.phase = QLabel("")
        self.phase.setObjectName("small")
        self.phase.setWordWrap(True)
        pbox.addWidget(self.phase)
        prow = QHBoxLayout()
        prow.setContentsMargins(0, 0, 0, 0)
        prow.setSpacing(6)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setAccessibleName(_tr("ui.update.title"))
        prow.addWidget(self.progress_bar, 1)
        self.progress_text = QLabel("")
        self.progress_text.setObjectName("small")
        prow.addWidget(self.progress_text)
        pbox.addLayout(prow)
        self.progress_box.setVisible(False)
        lay.addWidget(self.progress_box)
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
        self.btn_install = QPushButton(_tr("ui.update.install_now"))
        self.btn_install.setObjectName("primary")
        self.btn_install.setToolTip(_tr("ui.update.install_portable_hint"))
        self.btn_install.setAccessibleName(_tr("ui.update.install_now"))
        self.btn_install.clicked.connect(lambda: self._request_install(manual=True))
        self.btn_install.setEnabled(False)
        self.btn_install.setVisible(False)
        act.addWidget(self.btn_install)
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
        # ZH: 任务05：四档更新方式与总开关的唯一策略视图；修改立即撤销旧计划/任务并刷新服务。 EN: Task 05: single policy view for the four modes and master switch; changes revoke old plans/tasks and refresh the service immediately.
        prow = QHBoxLayout()
        prow.setContentsMargins(0, 0, 0, 0)
        prow.setSpacing(6)
        self.lbl_policy_mode = QLabel(_tr("ui.update.policy.mode"))
        prow.addWidget(self.lbl_policy_mode)
        self.update_mode = QComboBox()
        for _mid in UP.MODES:
            self.update_mode.addItem(_tr("ui.update.mode." + _mid), _mid)
        self.update_mode.setAccessibleName(_tr("ui.update.policy.mode"))
        self.update_mode.setToolTip(_tr("ui.update.policy.mode"))
        prow.addWidget(self.update_mode, 1)
        lay.addLayout(prow)
        self.policy_info = QLabel("")
        self.policy_info.setWordWrap(True)
        self.policy_info.setObjectName("small")
        lay.addWidget(self.policy_info)
        self._dec = {}
        self._downloaded_path = None
        self._download = {"running": False, "cancel": threading.Event(), "progress": 0, "received": 0, "total": 0,
                          "phase": "", "rate_bps": 0.0, "samples": deque(maxlen=48), "result": None, "message": "",
                          "identity": None, "failed": False}
        self._display_text_cache = {}
        self.channel.currentIndexChanged.connect(self._settings_changed)
        self.allow_net.toggled.connect(self._settings_changed)
        self.update_mode.currentIndexChanged.connect(self._policy_mode_changed)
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
            _pol = getattr(self.win, "update_policy", None)
            if _pol is not None:
                try:
                    self.allow_net.setChecked(bool(_pol.effective().allow_network))
                except Exception:
                    self.allow_net.setChecked(bool(self.svc.allow_network))
            else:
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
        self._sync_policy_ui()

    def _sync_policy_ui(self) -> None:
        """ZH: 显示策略唯一权威状态与降级原因；第 4 档在能力不可用时明确标注不可用。 EN: Show the single authoritative policy state and fallback reasons; mode 4 is clearly marked unavailable when capability is absent."""
        policy = getattr(self.win, "update_policy", None)
        if policy is None:
            self.update_mode.setEnabled(False)
            self.policy_info.setText(getattr(self.win, "_update_policy_notice", "") or getattr(self.win, "_update_policy_error", ""))
            return
        try:
            eff = policy.effective(); summ = policy.summary()
            self._updating = True
            try:
                idx = self.update_mode.findData(eff.mode)
                if idx >= 0:
                    self.update_mode.setCurrentIndex(idx)
                cap = eff.exit_auto_capability
                allowed4 = bool(getattr(cap, "allowed", getattr(cap, "available", False)))
                i4 = self.update_mode.findData(UP.MODE_UPDATE_ON_EXIT)
                if i4 >= 0:
                    item = self.update_mode.model().item(i4)
                    if item is not None:
                        item.setEnabled(bool(allowed4))
                    # 第四档退出自动安装仍按能力禁用；第三档后台自动下载已接入，不再显示“尚未接入”旧提示。
                    # Mode 4 exit auto-install stays disabled by capability; mode 3 background auto-download is wired, so the old “not wired” copy is removed.
                    self.update_mode.setItemData(i4, _tr("ui.update.policy.exit_unavailable"), Qt.ToolTipRole)
                i3 = self.update_mode.findData(UP.MODE_DOWNLOAD_ASK)
                if i3 >= 0:
                    self.update_mode.setItemData(i3, "", Qt.ToolTipRole)
            finally:
                self._updating = False
            lang_en = _i18n.current_language() == "en-US"
            mode_name = (summ.mode_en if lang_en else summ.mode_zh) or eff.mode
            net = _tr("ui.update.policy.network_on") if eff.allow_network else _tr("ui.update.policy.network_off")
            reason = (summ.reason_en if lang_en else summ.reason_zh) or ""
            lines = [_tr("ui.update.policy.effective", _0=mode_name, _1=net, _2=reason)]
            if eff.fallback_from:
                lines.append(_tr("ui.update.policy.fallback", _0=eff.fallback_from, _1=mode_name))
            if eff.mode == UP.MODE_DOWNLOAD_ASK and not bool(getattr(eff, "auto_download", False)):
                # ZH: 仅在策略确实不允许自动下载时才提示能力限制；第三档已接入后台自动下载，第四档降级由 fallback 行说明退出自动安装未启用。
                # EN: Only claim the capability limit when the policy truly disallows auto-download; mode 3 is wired and mode-4 fallback is explained by the fallback line.
                lines.append(_tr("ui.update.policy.capability_not_enabled"))
            notice = getattr(self.win, "_update_policy_notice", "") or getattr(self.win, "_update_policy_error", "")
            if notice:
                lines.insert(0, notice)
            self.policy_info.setText("\n".join(lines))
        except Exception as exc:
            self.policy_info.setText(type(exc).__name__ + ": " + str(exc))

    def _apply_policy_result_to_service(self, res) -> None:
        """ZH: 策略变化后把生效联网授权/模式同步到更新服务并撤销旧下载/安装提示。 EN: Push the effective consent/mode to the update service after a policy change and drop stale download/install prompts."""
        try:
            allow = bool(res.allow_network)
            channel = self.channel.currentData()
            if self.svc.source_mode == "custom":
                self.svc.configure(channel=channel, allow_network=allow, source=self._swap_source_for_channel(self.source.text().strip(), channel))
            else:
                self.svc.configure(channel=channel, allow_network=allow)
        except Exception:
            pass
        self._verified_plan = None; self.verified_plan = None
        self._auto_prompt_pending = False
        self._reset_download_state()

    def _policy_mode_changed(self, *a) -> None:
        """ZH: 用户修改更新方式：自动档即授权联网；第 4 档能力不足时由策略降为下载后确认，绝不伪装自动安装。 EN: User changes the update mode: automatic modes imply consent; mode 4 falls back to download-then-confirm when unavailable, never pretending unattended install works."""
        if getattr(self, "_updating", False):
            return
        policy = getattr(self.win, "update_policy", None)
        if policy is None:
            return
        mode = self.update_mode.currentData()
        try:
            res = policy.apply_policy(str(mode), bool(self.allow_net.isChecked()))
        except Exception as exc:
            self.policy_info.setText(type(exc).__name__ + ": " + str(exc))
            return
        self._apply_policy_result_to_service(res)
        self._sync_form(); self._update_source_caption(); self._update_trust_label(); self._refresh_state()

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
        _pol = getattr(self.win, "update_policy", None)
        if _pol is not None:
            try:
                _pol.note_source_changed()
            except Exception:
                pass
        self._verified_plan = None; self.verified_plan = None; self._auto_prompt_pending = False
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
        old_channel = self.svc.channel
        _pol = getattr(self.win, "update_policy", None)
        if _pol is not None:
            try:
                if bool(_pol.effective().allow_network) != bool(allow):
                    _res = _pol.set_network(bool(allow))
                    allow = bool(_res.allow_network)
            except Exception:
                pass
        if self.svc.source_mode == "custom":
            src = self._swap_source_for_channel(self.source.text().strip(), channel)
            self.svc.configure(channel=channel, allow_network=allow, source=src)
        else:
            self.svc.configure(channel=channel, allow_network=allow)
        if _pol is not None and channel != old_channel:
            try:
                _pol.note_channel_changed()
            except Exception:
                pass
        if _pol is not None:
            self._verified_plan = None; self.verified_plan = None; self._auto_prompt_pending = False
        self._sync_form()
        self._update_source_caption()
        self._update_trust_label()
        self._refresh_state()

    def _restore_official(self):
        "ZH: 恢复官方源只选择当前通道的官方配置，不改变联网授权、不清除跳过记录，也不自动请求。\n\nEN: Restoring the official source only selects the current channel official config; consent, skipped versions and network requests stay untouched."
        self.svc.configure(channel=self.channel.currentData(), allow_network=self.allow_net.isChecked(), source_mode="official")
        _pol = getattr(self.win, "update_policy", None)
        if _pol is not None:
            try:
                _pol.note_source_changed()
            except Exception:
                pass
        self._verified_plan = None; self.verified_plan = None; self._auto_prompt_pending = False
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
        _pol = getattr(self.win, "update_policy", None)
        if _pol is not None:
            try:
                _pol.note_setting_changed("restore_skipped")
            except Exception:
                pass
        self._refresh_state()

    def _skip(self):
        ver = str((self._dec.get("target") or {}).get("version") or "")
        self.svc.skip_current()
        _pol = getattr(self.win, "update_policy", None)
        if _pol is not None:
            try:
                _pol.note_version_skipped(ver)
            except Exception:
                pass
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

    def _handoff_module(self):
        "ZH: 延迟载入安装交接模块；缺少时返回 None 而不执行任何安装动作。 EN: Lazily load the install handoff module; return None without any install action when unavailable."
        try:
            from .. import update_handoff as mod
            return mod
        except Exception:
            return None

    def _is_windows_installer(self, dec) -> bool:
        "ZH: 仅 Windows 安装版与安装形态匹配的已核验安装器资产可进入退出并安装流程；便携 ZIP 永不计入。 EN: Only a verified Windows installer asset whose install form matches can enter exit-and-install; portable ZIPs never qualify."
        target = (dec or {}).get("target") or {}
        asset = target.get("_asset") or {}
        pinfo = getattr(self.svc, "platform_info", {}) or {}
        return (str(asset.get("install_form", "")).casefold() == "installer"
                and str(asset.get("os", "")).casefold() == "windows"
                and str(pinfo.get("os", "")).casefold() == "windows"
                and str(pinfo.get("install_form", "")).casefold() == "installer")

    def _validate_plan_path(self, path):
        "ZH: 调用交接层重新核对签名目录与文件；不得凭下载缓存路径直接执行。 EN: Ask the handoff layer to re-verify catalog and file; never execute a cache path directly."
        mod = self._handoff_module()
        if mod is None or not hasattr(mod, "build_install_plan"):
            raise RuntimeError("install handoff verification unavailable")
        cache_dir = Path(self.win._cache_root) / "software_downloads"
        return mod.build_install_plan(self.svc, path, cache_dir=cache_dir)

    def _reverify_plan(self, plan):
        "ZH: 安装前再次复核计划的身份/目录/文件；失败抛错并由调用者显示原因。 EN: Re-verify plan identity/catalog/file before install; failures raise and are shown by caller."
        mod = self._handoff_module()
        if mod is None or not hasattr(mod, "build_install_plan"):
            raise RuntimeError("install handoff verification unavailable")
        if hasattr(mod, "verify_install_plan"):
            return mod.verify_install_plan(self.svc, plan)
        path = plan.get("installer_path") or plan.get("path") or ""
        cache_dir = plan.get("cache_dir") or (Path(self.win._cache_root) / "software_downloads")
        fresh = mod.build_install_plan(self.svc, path, cache_dir=cache_dir)
        if str(fresh.get("identity", "")) != str(plan.get("identity", "")) or not fresh.get("identity"):
            raise ValueError("install plan identity changed")
        return fresh

    def _phase_text(self, phase: str) -> str:
        "ZH: 将下载阶段映射为中英双语文案；未知阶段不伪装成成功。 EN: Map download phases to bilingual copy; unknown phases never masquerade as success."
        key = str(phase or "").strip()
        if key in ("connecting", "downloading", "verifying", "verified", "cached", "failed", "cancelled"):
            return _tr("ui.update.phase." + key)
        return ""

    def _refresh_phase_ui(self, target, primary, running):
        "ZH: 按真实阶段/已收字节更新进度条与文案；下载中至少每秒 5 次由 200ms 定时器刷新，不伪造进度。 EN: Update bar/copy from real phase and received bytes; the 200ms timer refreshes at least 5 times/s while downloading and never fabricates progress."
        if not hasattr(self, "progress_box"):
            return
        dl = self._download
        phase = str(dl.get("phase") or "")
        has_plan = bool(self._verified_plan) and not running
        asset = ((target or {}).get("_asset") or {})
        try:
            total = int(dl.get("total") or asset.get("bytes") or 0)
        except Exception:
            total = 0
        try:
            received = int(dl.get("received") or 0)
        except Exception:
            received = 0
        if has_plan:
            phase = "verified"
            received = total or received
        show = bool(target) and (running or phase in ("verifying", "verified", "cached", "failed", "cancelled")
                                 or (self._download.get("message") and phase))
        self.progress_box.setVisible(bool(show))
        if not show:
            return
        if running and phase in ("", "connecting"):
            phase = "connecting"
        elif running and phase not in ("verifying", "cached"):
            phase = "downloading"
        p_text = self._phase_text(phase)
        if p_text:
            self.phase.setText(p_text)
        pct = int(round(received * 100.0 / total)) if total > 0 else int(dl.get("progress", 0) or 0)
        if phase in ("verifying", "verified", "cached"):
            pct = 100
        pct = max(0, min(100, pct))
        self.progress_bar.setValue(int(pct * 10))
        prog = _tr("ui.update.progress", _0=format_bytes(received), _1=format_bytes(total) if total > 0 else "—", _2=str(pct))
        if running and phase == "downloading":
            rate = format_rate(dl.get("rate_bps") or 0)
            if rate:
                prog += " · " + _tr("ui.update.speed", _0=rate)
        self.progress_text.setText(prog)

    def _maybe_start_cache_probe(self, dec, target, primary, running):
        "ZH: 对话框打开或稍后重开时，若已存在缓存文件则在后台复核，启用“立即安装”；不会自动弹安装确认。 EN: When opened or reopened, verify an existing cache file in the background to enable Install now; never auto-prompt."
        if not hasattr(self, "progress_box"):
            return
        ctx = self._download_context(target)
        probe = self._cache_probe
        if probe.get("identity") != ctx:
            probe = {"identity": ctx, "running": False, "result": None, "handled": False, "failed_identity": None}
            self._cache_probe = probe
        if (running or not target or not primary or not self._is_windows_installer(dec)
                or self._verified_plan is not None or probe.get("running") or probe.get("handled")
                or probe.get("failed_identity") == ctx):
            return
        asset = target.get("_asset") or {}
        fn = str(asset.get("filename") or "")
        if not fn:
            return
        path = Path(self.win._cache_root) / "software_downloads" / fn
        if not path.is_file():
            probe["handled"] = True
            return
        probe.update({"running": True, "identity": ctx, "path": str(path), "result": None})
        self._download["phase"] = "cached"

        def work(p=probe, pp=path):
            try:
                plan = self._validate_plan_path(pp)
                p["result"] = {"path": str(pp), "plan": plan}
            except Exception as exc:
                p["result"] = {"error": str(exc)}
            finally:
                p["running"] = False
        threading.Thread(target=work, name="SoftwareCacheProbe", daemon=True).start()

    def _consume_cache_probe(self, dec, target, primary, running):
        "ZH: 处理后台缓存复核结果；成功则绑定资产身份并启用安装，失败则禁用并明确提示缓存变化/校验失败。 EN: Consume background cache verification; bind asset identity on success, disable install and report changed/failed cache on failure."
        probe = self._cache_probe
        res = probe.get("result") if isinstance(probe, dict) else None
        if running or not isinstance(res, dict) or probe.get("running"):
            return
        probe["result"] = None
        probe["handled"] = True
        if not target or not primary or not self._is_windows_installer(dec):
            return
        if res.get("plan") and res.get("path"):
            self._verified_plan = res["plan"]
            self._downloaded_path = res["path"]
            self._result_context = self._download_context(target)
            self._download["message"] = _tr("ui.update.downloaded", _0=res["path"])
            self._download["phase"] = "verified"
            if hasattr(self, "btn_open"):
                self.btn_open.setEnabled(True)
        else:
            probe["failed_identity"] = probe.get("identity")
            self._verified_plan = None
            self._download["phase"] = "failed"
            self._download["message"] = _tr("ui.update.cache_invalid")
            if hasattr(self, "btn_install"):
                self.btn_install.setEnabled(False)

    def _refresh_state(self):
        "ZH: 同步真实服务、下载阶段与缓存复核状态；旧任务/旧缓存结果不得覆盖当前归属。 EN: Sync real service, download phase and cache-probe state; stale tasks/results never overwrite current ownership."
        try:
            usable = self.svc.decision(self.win.components.installed_versions())
        except Exception as exc:
            usable = {"state": "error", "reason": type(exc).__name__, "detail": str(exc)}
        self._dec = usable
        ctx_now = self._download_context()
        if ((self._download.get("identity") is not None and self._download.get("identity") != ctx_now)
                or (self._result_context is not None and self._result_context != ctx_now)):
            self._reset_download_state()
        state = usable.get("state")
        cd = usable.get("cached_decision")
        effective = usable
        if state != "update_available" and isinstance(cd, dict) and cd.get("state") == "update_available":
            effective = cd
        target = effective.get("target")
        self._effective_target = target
        blocked_cached = self._network_cache_blocked(usable)
        running = bool(self._download.get("running"))
        primary = state == "update_available" and not blocked_cached
        self._consume_cache_probe(effective, target, primary, running)
        self._maybe_start_cache_probe(effective, target, primary, running)
        text = self._state_text(usable)
        if blocked_cached:
            text = _tr("ui.update.state.no_network") + "\n" + _tr("ui.update.cached")
            if target:
                text += " · " + _tr("ui.update.state.update_available", _0=target.get("version", ""))
        if effective is not usable and not blocked_cached:
            text += "\n" + _tr("ui.update.cached")
        if running:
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
            self.btn_download.setEnabled(primary and not running)
        else:
            self.badge.setVisible(False)
            self._set_display_text("detail", "", self.detail.setText)
            self._set_display_text("notes", "", self.notes.setPlainText)
            self._set_display_text("warnings", "", self.warnings.setText)
            self.btn_skip.setEnabled(False)
            self.btn_download.setEnabled(False)
        installer_target = self._is_windows_installer(effective) and bool(target)
        if hasattr(self, "btn_install"):
            self.btn_install.setVisible(installer_target)
            self.btn_install.setEnabled(bool(installer_target and self._verified_plan and primary and not running))
            if installer_target and not self._verified_plan:
                self.btn_install.setToolTip(_tr("ui.update.instructions"))
            elif installer_target:
                self.btn_install.setToolTip(_tr("ui.update.install_ready.body", _0=str(self.svc.host_version),
                                                   _1=str((target or {}).get("version", ""))))
        if running:
            self.btn_cancel.setEnabled(True)
            self.btn_open.setEnabled(bool(self._downloaded_path))
            self.btn_download.setText(_tr("ui.update.download"))
        else:
            self.btn_cancel.setEnabled(False)
            res = self._download.get("result")
            if isinstance(res, dict):
                self._download["result"] = None
                if res.get("path"):
                    self._downloaded_path = res["path"]
                    self._result_context = self._download_context(target)
                    self._download["message"] = _tr("ui.update.downloaded", _0=res["path"])
                    self._download["failed"] = False
                    if res.get("plan"):
                        self._verified_plan = res["plan"]
                        self.verified_plan = res["plan"]
                        self._download["phase"] = "verified"
                        self._auto_prompt_pending = True
                        self._schedule_auto_prompt()
                    elif res.get("plan_error"):
                        self._verified_plan = None
                        self._download["phase"] = "failed"
                        self._download["message"] = (_tr("ui.update.downloaded", _0=res["path"]) + "\n" +
                                                     _tr("ui.update.install_not_ready", _0=str(res.get("plan_error"))))
                    else:
                        self._verified_plan = None
                        self._download["phase"] = "verified"
                    self.btn_open.setEnabled(True)
                else:
                    self._downloaded_path = None
                    self._verified_plan = None
                    self.verified_plan = None
                    self.btn_open.setEnabled(False)
                    self._download["failed"] = True
                    code = str(res.get("code") or "")
                    if code == "cancelled":
                        self._download["phase"] = "cancelled"
                        self._download["message"] = _tr("ui.update.phase.cancelled")
                    else:
                        self._download["phase"] = "failed"
                        self._download["message"] = _tr("ui.update.download_failed", _0=res.get("error", ""))
                self._set_display_text("status", self._state_text(self._dec) + "\n" + self._download["message"], self.status.setText)
                self.btn_download.setEnabled(primary)
            self.btn_download.setText((_tr("ui.update.retry") if self._download.get("failed") else _tr("ui.update.download")))
            if hasattr(self, "btn_install"):
                self.btn_install.setEnabled(bool(installer_target and self._verified_plan and primary))
        self._refresh_phase_ui(target, primary, running)

    def _schedule_auto_prompt(self):
        "ZH: 下载核验成功后在下一次事件循环询问一次安装；不阻塞下载线程/界面刷新。 EN: Ask once on the next event-loop turn after verified download; never block the worker or refresh."
        if self._auto_prompt_scheduled or self._closed:
            return
        self._auto_prompt_scheduled = True
        QTimer.singleShot(0, self._auto_prompt_if_ready)

    def _auto_prompt_if_ready(self):
        "ZH: 自动安装确认只在本次下载验证成功后触发一次，且资产身份未提示过；稍后/关闭后不重复自动弹框。 EN: Auto confirmation fires only after this download verifies and for an unprompted asset identity; Later/close suppresses repeats."
        self._auto_prompt_scheduled = False
        if self._closed or self._prompting or not self._auto_prompt_pending:
            return
        plan = self._verified_plan
        if not plan:
            self._auto_prompt_pending = False
            return
        self._auto_prompt_pending = False
        ident = str(plan.get("identity") or plan.get("asset_sha256") or "")
        if ident and ident in self.win._update_prompted_identities:
            return
        self._request_install(manual=False)

    def _request_install(self, manual: bool = True):
        "ZH: 用户点击“立即安装”或下载完成自动确认；显示前再次复核签名目录/资产路径/大小/摘要，失败禁用并报原因。 EN: Resume install on user click or after verified download; re-verify catalog/asset path/size/digest before prompting and disable with reason on failure."
        if self._prompting or self._closed:
            return
        plan = self._verified_plan
        if not plan:
            if manual:
                self._set_display_text("status", self._state_text(self._dec) + "\n" + _tr("ui.update.install_not_ready", _0="not verified"), self.status.setText)
            return
        try:
            fresh = self._reverify_plan(plan)
        except Exception as exc:
            self._verified_plan = None
            self.btn_install.setEnabled(False)
            self._download["phase"] = "failed"
            self._download["message"] = _tr("ui.update.install_recheck_failed", _0=str(exc))
            self._set_display_text("status", self._state_text(self._dec) + "\n" + self._download["message"], self.status.setText)
            return
        self._prompting = True
        try:
            choice = self.win._confirm_install_ready(self, fresh, manual=bool(manual))
        finally:
            self._prompting = False
        if choice == "install":
            self.verified_plan = fresh
            self.install_action = True
            self.accept()

    def _start_download(self):
        "ZH: 启动线程流式下载；真实阶段/进度由服务回调，完成后再做安装资产复核。 EN: Start streaming download in a worker; real phases/progress come from service callbacks and install-asset re-verification happens afterwards."
        dec = self._dec or {}
        if dec.get("state") != "update_available" or not dec.get("target"):
            return
        if self._network_cache_blocked(dec):
            return
        asset = dec["target"].get("_asset")
        if not asset or self._download.get("running"):
            return
        cancel = threading.Event()
        ctx = self._download_context()
        dl = {"running": True, "cancel": cancel, "progress": 0, "received": 0,
              "total": int(asset.get("bytes") or 0), "phase": "connecting", "rate_bps": 0.0,
              "samples": deque(maxlen=48), "result": None, "message": "", "identity": ctx, "failed": False}
        self._download = dl
        self._verified_plan = None
        self.verified_plan = None
        self.install_action = False
        self._downloaded_path = None
        self._result_context = None
        self._cache_probe = {"identity": ctx, "running": False, "result": None, "handled": True, "failed_identity": None}
        self._auto_prompt_pending = False
        dest = self.win._cache_root / "software_downloads"
        self.btn_download.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.btn_open.setEnabled(False)
        if hasattr(self, "btn_install"):
            self.btn_install.setEnabled(False)
        self._set_display_text("status", _tr("ui.update.downloading", _0="0"), self.status.setText)

        def progress(done, total):
            now = time.monotonic()
            try:
                done_i = int(done)
                total_i = int(total)
            except Exception:
                return
            dl["received"] = done_i
            dl["total"] = total_i
            dl["progress"] = int(done_i * 100 / max(1, total_i))
            dl["phase"] = "downloading"
            samples = dl.get("samples")
            if samples is not None:
                samples.append((now, done_i))
                while len(samples) > 2 and now - samples[0][0] > 1.0:
                    samples.popleft()
                if len(samples) >= 2 and now > samples[0][0]:
                    dl["rate_bps"] = max(0.0, (done_i - samples[0][1]) / max(1e-6, now - samples[0][0]))

        def phase(name):
            dl["phase"] = str(name or "")

        def work():
            try:
                try:
                    path = self.svc.download_asset(asset, dest, progress=progress, phase=phase, cancel=cancel)
                except TypeError:
                    path = self.svc.download_asset(asset, dest, progress=progress, cancel=cancel)
                dl["phase"] = "verifying"
                plan = None
                plan_error = None
                if self._is_windows_installer(dec):
                    try:
                        plan = self._validate_plan_path(path)
                        dl["phase"] = "verified"
                    except Exception as exc:
                        plan_error = str(exc)
                        dl["phase"] = "failed"
                else:
                    dl["phase"] = "verified"
                dl.update({"running": False, "result": {"path": str(path), "plan": plan, "plan_error": plan_error}})
            except Exception as exc:
                code = str(getattr(exc, "code", "") or "")
                dl.update({"running": False, "phase": "cancelled" if code == "cancelled" else "failed",
                           "result": {"error": str(exc), "code": code}})
        threading.Thread(target=work, name="SoftwareDownload", daemon=True).start()

    def _download_context(self, target=None):
        "ZH: 当前下载结果归属：源、通道、授权、目标版本与资产。任何变化都会让旧结果失效，但不会删除已下载文件。\n\nEN: Ownership of the current download result: source, channel, consent, target version and asset. Any change invalidates old results without deleting downloaded files."
        if target is None:
            target = self._effective_target if isinstance(getattr(self, "_effective_target", None), dict) else ((self._dec or {}).get("target") or {})
        target = target or {}
        asset = target.get("_asset") or {}
        return (str(self.svc.source or ""), str(self.svc.channel or ""), bool(self.svc.allow_network),
                str(self.svc.source_mode or ""), str(target.get("version") or ""),
                str(asset.get("filename") or ""), str(asset.get("sha256") or ""))

    def _reset_download_state(self):
        "ZH: 取消并丢弃旧异步归属、清空当前消息/打开目录/安装按钮；已下载文件保留在磁盘上。\n\nEN: Cancel/discard the old async ownership and clear the current message/open/install buttons; downloaded files stay on disk."
        old = self._download
        try:
            old.get("cancel").set()
        except Exception:
            pass
        self._download = {"running": False, "cancel": threading.Event(), "progress": 0, "received": 0,
                          "total": 0, "phase": "", "rate_bps": 0.0, "samples": deque(maxlen=48),
                          "result": None, "message": "", "identity": None, "failed": False}
        self._downloaded_path = None
        self._verified_plan = None
        self.verified_plan = None
        self._result_context = None
        self._cache_probe = {"identity": None, "running": False, "result": None, "handled": False, "failed_identity": None}
        self._auto_prompt_pending = False
        if hasattr(self, "btn_open"):
            self.btn_open.setEnabled(False)
        if hasattr(self, "btn_cancel"):
            self.btn_cancel.setEnabled(False)
        if hasattr(self, "btn_install"):
            self.btn_install.setEnabled(False)
        if hasattr(self, "btn_download"):
            self.btn_download.setText(_tr("ui.update.download"))
        if hasattr(self, "progress_box"):
            self.progress_box.setVisible(False)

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

    def done(self, result):
        "ZH: 对话框关闭时停止刷新定时器、取消仍在进行的下载/缓存复核；不运行安装器。 EN: On dialog close stop the timer and cancel any running download/cache probe; never run an installer here."
        self._closed = True
        try:
            self.timer.stop()
        except Exception:
            pass
        try:
            self._download.get("cancel").set()
        except Exception:
            pass
        super().done(result)
