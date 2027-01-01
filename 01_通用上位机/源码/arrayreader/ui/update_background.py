"""ZH: 第三档 download_ask 的后台自动下载协调器与非打断底栏提示。
EN: Background auto-download coordinator for the download_ask mode and its non-interrupting bottom activity strip.

ZH: 设计约束（task-05 / 主验收01 修复）：
  1. 只在启动检查（policy.claim_startup_check 允许的 startup 检查）完成后，且当前生效策略为自动下载档、已授权联网、安装器资产可用时自动开始；手动档/每次启动检查档不自动下载。
  2. 下载复用 SoftwareUpdateService.download_asset（真实流式进度/取消/校验）与 update_handoff.build_install_plan（签名目录/来源/通道/版本/缓存复核）；本模块不联网、不启动安装器、不停止采集。
  3. 录制或高负载采集时只推迟自动下载，恢复后再继续；绝不以停止采集换取带宽。
  4. 完成后在非模态、不抢焦点、不阻塞的底栏显示“更新已下载：安装/稍后/打开位置”；不弹模态框、不主动激活或聚焦窗口。安装按钮只调用主窗口既有 _confirm_install_ready + _begin_install_exit（用户主动确认后才进入原退出/交接流程）。
  5. “稍后”保留已下载缓存/已验证计划并撤销本次待安装计划；再次打开更新窗口时由既有缓存复核流程重新验签并允许安装。
  6. 取消/失败清理本次新建的半成品与未交付文件，不自动重试（失败时显式“重试”）；来源/通道/授权/版本/目录过期等变化立即使旧进度/计划失效并隐藏提示。
  7. 第四档退出自动安装保持原策略：本模块从不自动安装或自动退出；能力不足时 update_on_exit 仍由策略降为 download_ask。
  8. 测试通过隔离 fetcher/opener 替身完成，禁止真实网络、真实安装器与真实设备。
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from .. import i18n as _i18n
from .. import update_policy as UP
from .update_dialogs import format_bytes, format_rate

__all__ = ["UpdateActivityStrip", "BackgroundUpdateCoordinator", "INVALIDATING_PLAN_CODES"]

# ZH: 这些计划复核失败码表示“旧结果已漂移”，应按失效处理而不是可重试失败。 EN: Plan verification failures meaning the old result drifted are invalidated rather than retryable failures.
INVALIDATING_PLAN_CODES = frozenset({
    "source_changed", "channel_changed", "target_changed", "target_skipped", "asset_changed",
    "installer_changed", "cache_dir_changed", "current_version_changed", "identity_mismatch",
    "catalog_expired", "catalog_changed", "invalid_catalog", "no_source", "no_trust", "bad_source",
})

_TERMINAL_STATES = ("idle", "invalidated", "installing", "closed", "waiting_check", "later")


def _lang_en() -> bool:
    "ZH: 当前界面语言是否为英文。 EN: Whether the current UI language is English."
    try:
        return str(_i18n.current_language()) == "en-US"
    except Exception:
        return False


def _t(zh: str, en: str) -> str:
    "ZH: 本模块新增文案的中英选择。 EN: Bilingual selection for copy introduced by this module."
    return en if _lang_en() else zh


def _tr_or(key: str, zh: str, en: str) -> str:
    "ZH: 优先复用既有 i18n 键；缺失时回退本地中英文。 EN: Prefer an existing i18n key, falling back to local bilingual copy when missing."
    try:
        value = _i18n.tr(key)
        if value and str(value) != key:
            return str(value)
    except Exception:
        pass
    return _t(zh, en)


def _parse_utc(text: Any) -> Optional[datetime]:
    "ZH: 解析 UTC Z 时间戳；无效返回 None。 EN: Parse a UTC Z timestamp; None when invalid."
    s = str(text or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z") or s.endswith("z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _phase_text(phase: str) -> str:
    "ZH: 下载阶段文案（复用既有 i18n 键）。 EN: Download phase text (reusing existing i18n keys)."
    key = str(phase or "").strip()
    mapping = {
        "connecting": ("ui.update.phase.connecting", "连接中…", "Connecting…"),
        "downloading": ("ui.update.phase.downloading", "下载中…", "Downloading…"),
        "verifying": ("ui.update.phase.verifying", "正在校验…", "Verifying…"),
        "cached": ("ui.update.phase.cached", "已缓存，正在复核", "Cached, re-verifying"),
        "verified": ("ui.update.phase.verified", "已验证，可安装", "Verified, ready to install"),
        "failed": ("ui.update.phase.failed", "下载或校验失败", "Download or verification failed"),
        "cancelled": ("ui.update.phase.cancelled", "已取消下载", "Download cancelled"),
    }
    if key in mapping:
        return _tr_or(*mapping[key])
    return _t("未知阶段", "Unknown phase") if key else ""


# ---------------------------------------------------------------------------
# Status-bar task item and non-modal details panel | ZH: 状态栏任务项与非模态详情层
# ---------------------------------------------------------------------------
def _qcolor(value: Any, fallback: str = "#0078D4") -> QColor:
    "ZH: 安全解析颜色；无效时回退。 EN: Parse a colour safely with fallback."
    c = QColor(str(value or fallback))
    return c if c.isValid() else QColor(fallback)


class _StatusProgressLine(QWidget):
    """ZH: 自绘 3px 状态栏进度/活动线，继承主题色，绝不使用系统进度框。
    EN: Custom-painted 3px status-bar progress/activity line; inherits theme colours and never uses a system progress widget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("updateActivityProgressLine")
        self.setFixedHeight(3)
        self.setFixedWidth(76)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._value = 0
        self._indeterminate = False
        self._tone = "accent"
        self._colors: dict = {}
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._advance)

    def value(self) -> int:
        "ZH: 兼容旧进度值语义（0–1000）。 EN: Compatibility progress value (0–1000)."
        return int(self._value)

    def minimum(self) -> int:
        return 0

    def maximum(self) -> int:
        return 1000

    def is_indeterminate(self) -> bool:
        return bool(self._indeterminate)

    def set_colors(self, colors) -> None:
        self._colors = dict(colors or {})
        self.update()

    def set_state(self, progress, *, indeterminate: bool = False, tone: str = "accent") -> None:
        try:
            pct = 0 if progress is None else max(0, min(100, int(progress)))
        except Exception:
            pct = 0
        self._value = int(pct * 10)
        self._indeterminate = bool(indeterminate)
        self._tone = str(tone or "accent")
        if self._indeterminate and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _advance(self) -> None:
        self._phase = (self._phase + 0.055) % 1.0
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self._indeterminate and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tone_color(self) -> QColor:
        c = self._colors or {}
        mapping = {
            "accent": ("accent", "#0078D4"),
            "ok": ("ok", "#2E7D32"),
            "warn": ("warn", "#B26A00"),
            "error": ("error", "#C62828"),
            "weak": ("weak", "#777777"),
        }
        key, fallback = mapping.get(self._tone, mapping["accent"])
        return _qcolor(c.get(key), fallback)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            w = float(max(1, self.width()))
            h = float(max(1, self.height()))
            c = self._colors or {}
            track = _qcolor(c.get("border") or c.get("weak"), "#999999")
            track.setAlpha(120)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(track))
            p.drawRoundedRect(QRectF(0.0, 0.0, w, h), h / 2.0, h / 2.0)
            fill = self._tone_color()
            if self._indeterminate:
                seg = max(16.0, w * 0.34)
                x = -seg + (w + seg) * self._phase
                x0 = max(0.0, x)
                x1 = min(w, x + seg)
                if x1 > x0:
                    p.setBrush(QBrush(fill))
                    p.drawRoundedRect(QRectF(x0, 0.0, x1 - x0, h), h / 2.0, h / 2.0)
            else:
                ratio = max(0.0, min(1.0, self._value / 1000.0))
                fw = w * ratio
                if fw > 0:
                    p.setBrush(QBrush(fill))
                    p.drawRoundedRect(QRectF(0.0, 0.0, max(fw, min(2.0, w)), h), h / 2.0, h / 2.0)
        finally:
            p.end()


class _UpdateTaskSlot(QWidget):
    "ZH: 状态栏中更新入口的单一占位（任务项或 sb_update 二选一）。 EN: Single status-bar slot for the update entry (either the task item or sb_update)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sb_update_task")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)


class _StatusTaskItem(QPushButton):
    """ZH: VS Code 风格状态栏更新任务项：紧凑文案 + 自绘进度线；Tab 聚焦、Enter/Space/单击打开详情、右键取消入口。
    EN: VS Code-style status-bar update task item: compact copy + custom progress line; Tab focus, Enter/Space/click opens details, right-click exposes cancel."""

    def __init__(self, strip):
        super().__init__("")
        self._strip = strip
        self._view: dict = {}
        self._status: dict = {}
        self._density = "normal"
        self._context_menu = None
        self.setObjectName("updateActivityTask")
        self.setFlat(True)
        self.setAutoDefault(False)
        self.setDefault(False)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setStyleSheet("padding:0;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 0, 7, 0)
        lay.setSpacing(6)
        self.lbl_text = QLabel("")
        self.lbl_text.setObjectName("updateActivityText")
        self.lbl_text.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.lbl_text.setFocusPolicy(Qt.NoFocus)
        self.lbl_text.setStyleSheet("padding:0;background:transparent;border:0;")
        lay.addWidget(self.lbl_text, 0, Qt.AlignVCenter)
        self.progress_line = _StatusProgressLine(self)
        self.progress_line.hide()
        lay.addWidget(self.progress_line, 0, Qt.AlignVCenter)
        self.clicked.connect(self._strip._on_status_clicked)

    def set_density(self, mode: str) -> None:
        mode = mode if mode in ("normal", "compact", "minimal") else "normal"
        if mode == self._density:
            return
        self._density = mode
        self._apply_status()

    def set_view(self, view: dict, status: dict) -> None:
        self._view = dict(view or {})
        self._status = dict(status or {})
        self._apply_status()

    def _apply_status(self) -> None:
        s = self._status or {}
        mode = self._density
        key = "text_minimal" if mode == "minimal" else ("text_compact" if mode == "compact" else "text_full")
        text = str(s.get(key) or s.get("icon") or "•")
        self.lbl_text.setText(text)
        self.lbl_text.setVisible(bool(text))
        summary = str(s.get("summary") or text)
        detail = str(s.get("detail") or "")
        acc = str(s.get("accessible") or summary)
        tip = str(s.get("tooltip") or (summary + ("\n" + detail if detail else "")))
        self.setToolTip(tip)
        self.setAccessibleName(acc)
        self.setAccessibleDescription(detail or summary)
        show_line = bool(s.get("show_line")) and mode == "normal" and (s.get("progress") is not None or bool(s.get("indeterminate")))
        self.progress_line.setVisible(show_line)
        if show_line:
            self.progress_line.set_state(s.get("progress"), indeterminate=bool(s.get("indeterminate")), tone=str(s.get("tone") or "accent"))
        else:
            self.progress_line.set_state(None, indeterminate=False, tone=str(s.get("tone") or "accent"))
        hint = self.sizeHint()
        self.setFixedSize(hint.width(), hint.height())
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        fm = self.lbl_text.fontMetrics()
        text = self.lbl_text.text() or "•"
        h = max(22, fm.height() + 6)
        if self._density == "minimal":
            return QSize(max(24, fm.horizontalAdvance(text) + 16), h)
        if self._density == "compact":
            return QSize(max(40, fm.horizontalAdvance(text) + 18), h)
        show_line = bool(self._status.get("show_line"))
        tw = fm.horizontalAdvance(text)
        w = tw + 14 + (82 if show_line else 0)
        return QSize(max(96, w), h)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange, QEvent.PaletteChange):
            self.updateGeometry()
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.hasFocus():
            return
        p = QPainter(self)
        try:
            accent = _qcolor(self._strip.theme_color("accent"), "#0078D4")
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(accent, 1))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 3, 3)
        finally:
            p.end()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.click()
            event.accept()
            return
        if event.key() == Qt.Key_Escape:
            self._strip.request_close_details()
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        menu = self.build_context_menu()
        if menu is None:
            return
        self._context_menu = menu
        menu.popup(event.globalPos())

    def build_context_menu(self):
        view = self._view or {}
        if not view:
            return None
        labels = view.get("labels") or {}
        strip = self._strip
        menu = QMenu(self)
        menu.setObjectName("updateTaskContextMenu")

        def add(text, sig, enabled=True):
            act = menu.addAction(str(text))
            act.setEnabled(bool(enabled))
            act.triggered.connect(lambda checked=False, s=sig: s.emit())
            return act

        details_open = bool(view.get("details_visible"))
        add(labels.get("details_collapse" if details_open else "details") or _t("详情", "Details"), strip.details_clicked)
        add(labels.get("open_window") or _t("打开更新窗口", "Open update window"), strip.open_window_clicked)
        if view.get("show_cancel"):
            menu.addSeparator()
            add(labels.get("cancel") or _t("取消下载", "Cancel download"), strip.cancel_clicked, view.get("cancel_enabled", True))
        if view.get("show_retry"):
            add(labels.get("retry") or _t("重试下载", "Retry download"), strip.retry_clicked, view.get("retry_enabled", True))
        if view.get("show_install") or view.get("show_later") or view.get("show_open"):
            menu.addSeparator()
            if view.get("show_install"):
                add(labels.get("install") or _t("安装", "Install"), strip.install_clicked)
            if view.get("show_later"):
                add(labels.get("later") or _t("稍后", "Later"), strip.later_clicked)
            if view.get("show_open"):
                add(labels.get("open") or _t("打开位置", "Open location"), strip.open_folder_clicked)
        if view.get("show_dismiss"):
            menu.addSeparator()
            add(labels.get("dismiss") or _t("关闭", "Dismiss"), strip.dismiss_clicked)
        return menu


class _UpdateDetailsPanel(QFrame):
    """ZH: 非模态更新详情层：与状态栏任务项共用同一快照；关闭不取消任务、不弹模态框、不抢焦点。
    EN: Non-modal update details panel sharing the task snapshot with the status-bar item; closing never cancels the task, opens no modal and steals no focus."""

    close_requested = Signal()

    def __init__(self, host):
        super().__init__(host)
        self._host = host
        self.setObjectName("updateTaskDetails")
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFrameShape(QFrame.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self.lbl_icon = QLabel("")
        self.lbl_icon.setObjectName("updateActivityIcon")
        self.lbl_icon.setFocusPolicy(Qt.NoFocus)
        self.lbl_icon.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        header.addWidget(self.lbl_icon, 0, Qt.AlignVCenter)
        self.lbl_summary = QLabel("")
        self.lbl_summary.setObjectName("updateActivitySummary")
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_summary.setFocusPolicy(Qt.NoFocus)
        header.addWidget(self.lbl_summary, 1)
        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("updateActivityClose")
        self.btn_close.setFlat(True)
        self.btn_close.setAutoDefault(False)
        self.btn_close.setDefault(False)
        self.btn_close.setFocusPolicy(Qt.TabFocus)
        self.btn_close.setFixedSize(22, 22)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        header.addWidget(self.btn_close, 0, Qt.AlignTop)
        outer.addLayout(header)
        self.lbl_detail = QLabel("")
        self.lbl_detail.setObjectName("updateActivityDetailText")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_detail.setFocusPolicy(Qt.NoFocus)
        outer.addWidget(self.lbl_detail)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        self.btn_open_folder = self._make_button("open_folder")
        self.btn_open_window = self._make_button("open_window")
        actions.addWidget(self.btn_open_folder)
        actions.addWidget(self.btn_open_window)
        actions.addStretch(1)
        self.btn_later = self._make_button("later")
        self.btn_install = self._make_button("install", primary=True)
        self.btn_cancel = self._make_button("cancel")
        self.btn_retry = self._make_button("retry")
        self.btn_dismiss = self._make_button("dismiss")
        for btn in (self.btn_later, self.btn_install, self.btn_cancel, self.btn_retry, self.btn_dismiss):
            actions.addWidget(btn)
            btn.setVisible(False)
        outer.addLayout(actions)
        self.setVisible(False)

    def _make_button(self, name: str, *, primary: bool = False) -> QPushButton:
        btn = QPushButton("")
        btn.setObjectName("primary" if primary else ("updateActivityBtn_" + name))
        btn.setAutoDefault(False)
        btn.setDefault(False)
        btn.setFocusPolicy(Qt.TabFocus)
        btn.setVisible(False)
        return btn

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def apply_theme(self, colors) -> None:
        c = dict(colors or {})
        bg = str(c.get("panel") or c.get("bg") or "#FFFFFF")
        border = str(c.get("border") or "#CCCCCC")
        text = str(c.get("text") or "#222222")
        weak = str(c.get("weak") or "#777777")
        selected = str(c.get("selected") or c.get("panel") or "#EEEEEE")
        accent = str(c.get("accent") or "#0078D4")
        self.setStyleSheet(
            "QFrame#updateTaskDetails{background:%s;border:1px solid %s;border-radius:6px;}"
            "QFrame#updateTaskDetails QLabel{background:transparent;border:0;color:%s;}"
            "QFrame#updateTaskDetails QLabel#updateActivitySummary{font-weight:600;font-size:13px;color:%s;}"
            "QFrame#updateTaskDetails QLabel#updateActivityDetailText{font-size:12px;color:%s;}"
            "QFrame#updateTaskDetails QLabel#updateActivityIcon{font-weight:600;color:%s;}"
            "QPushButton#updateActivityClose{border:0;background:transparent;color:%s;padding:0;min-height:0;}"
            "QPushButton#updateActivityClose:hover{background:%s;color:%s;}"
            "QPushButton#updateActivityClose:focus{border:1px solid %s;}"
            % (bg, border, text, text, weak, accent, weak, selected, text, accent)
        )


class UpdateActivityStrip(QWidget):
    """ZH: 状态栏后台更新任务控制器：拥有嵌入状态栏的紧凑任务项、行内取消与非模态详情层；不再悬浮/覆盖主窗口底部。
    EN: Controller for the status-bar background update task: owns the compact task item embedded in the status bar, inline cancel and non-modal details panel; never floats over the host."""

    install_clicked = Signal()
    later_clicked = Signal()
    open_folder_clicked = Signal()
    cancel_clicked = Signal()
    retry_clicked = Signal()
    dismiss_clicked = Signal()
    details_clicked = Signal()
    details_closed = Signal()
    open_window_clicked = Signal()

    def __init__(self, host: QWidget):
        super().__init__(host)
        self._host = host
        self._view: dict = {}
        self._active = False
        self._density = "normal"
        self._last_colors: dict = {}
        self._notified_active = False
        self.setObjectName("updateActivityStrip")
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAutoFillBackground(False)
        # ZH: 独立使用时控制器只作为不可见容器，保证子任务项可见可点；生产主窗口会把任务槽嵌入状态栏。 EN: Standalone controller is an invisible 1×1 container so the child task slot is visible/clickable; the production main window embeds the slot in the status bar.
        self.setFixedSize(1, 1)
        self.slot = _UpdateTaskSlot(self)
        self.status_item = _StatusTaskItem(self)
        self.inline_cancel = QPushButton("✕")
        self.inline_cancel.setObjectName("updateActivityCancelInline")
        self.inline_cancel.setFlat(True)
        self.inline_cancel.setAutoDefault(False)
        self.inline_cancel.setDefault(False)
        self.inline_cancel.setFocusPolicy(Qt.TabFocus)
        self.inline_cancel.setFixedSize(18, 18)
        self.inline_cancel.setCursor(Qt.PointingHandCursor)
        self.inline_cancel.setStyleSheet("padding:0;")
        self.inline_cancel.clicked.connect(lambda checked=False: self.cancel_clicked.emit())
        lay = QHBoxLayout(self.slot)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        lay.addWidget(self.status_item, 0, Qt.AlignVCenter)
        lay.addWidget(self.inline_cancel, 0, Qt.AlignVCenter)
        self.inline_cancel.hide()
        self.slot.hide()
        self.details_panel = _UpdateDetailsPanel(host)
        self.details_panel.btn_install.clicked.connect(lambda: self.install_clicked.emit())
        self.details_panel.btn_later.clicked.connect(lambda: self.later_clicked.emit())
        self.details_panel.btn_open_folder.clicked.connect(lambda: self.open_folder_clicked.emit())
        self.details_panel.btn_cancel.clicked.connect(lambda: self.cancel_clicked.emit())
        self.details_panel.btn_retry.clicked.connect(lambda: self.retry_clicked.emit())
        self.details_panel.btn_dismiss.clicked.connect(lambda: self.dismiss_clicked.emit())
        self.details_panel.btn_open_window.clicked.connect(lambda: self.open_window_clicked.emit())
        self.details_panel.btn_close.clicked.connect(self._on_close_requested)
        self.details_panel.close_requested.connect(self._on_close_requested)
        self._sync_theme()
        self._apply_density()
        try:
            host.installEventFilter(self)
        except Exception:
            pass

    # ---- legacy attribute facade -----------------------------------------
    @property
    def lbl_summary(self):
        return self.details_panel.lbl_summary

    @property
    def lbl_detail(self):
        return self.details_panel.lbl_detail

    @property
    def progress_bar(self):
        return self.status_item.progress_line

    @property
    def btn_details(self):
        return self.status_item

    @property
    def btn_install(self):
        return self.details_panel.btn_install

    @property
    def btn_later(self):
        return self.details_panel.btn_later

    @property
    def btn_open_folder(self):
        return self.details_panel.btn_open_folder

    @property
    def btn_cancel(self):
        return self.inline_cancel

    @property
    def details_cancel_btn(self):
        return self.details_panel.btn_cancel

    @property
    def btn_retry(self):
        return self.details_panel.btn_retry

    @property
    def btn_dismiss(self):
        return self.details_panel.btn_dismiss

    @property
    def btn_open_window(self):
        return self.details_panel.btn_open_window

    @property
    def btn_close(self):
        return self.details_panel.btn_close

    # ---- embedding / visibility -----------------------------------------
    def attach_to_layout(self, layout, index: int = 1):
        "ZH: 将任务项挂到状态栏布局（与 sb_update 同一槽位）；不重建任务或协调器。 EN: Embed the task slot into the status-bar layout (same slot as sb_update); never rebuilds the task or coordinator."
        self._statusbar_layout = layout
        parent = layout.parentWidget() if layout is not None else self._host
        if parent is not None and self.slot.parentWidget() is not parent:
            self.slot.setParent(parent)
        if layout is not None and layout.indexOf(self.slot) < 0:
            layout.insertWidget(max(0, int(index)), self.slot)
        self.slot.setVisible(bool(self._active))
        if self._active:
            self._notified_active = None
            self._notify_host_active(True)
        return self.slot

    def is_active(self) -> bool:
        return bool(self._active)

    def isVisible(self) -> bool:
        try:
            return bool(self.slot is not None and self.slot.isVisible())
        except Exception:
            return False

    def show(self) -> None:
        self._active = True
        try:
            if self.slot.parentWidget() is self:
                QWidget.setVisible(self, True)
            self.slot.setVisible(True)
        except Exception:
            pass
        self._sync_inline_cancel()
        self._notify_host_active(True)

    def hide(self) -> None:
        was = bool(self._active)
        self._active = False
        try:
            self.details_panel.hide()
        except Exception:
            pass
        try:
            self.slot.hide()
        except Exception:
            pass
        if was:
            self._notify_host_active(False)

    def setVisible(self, visible: bool) -> None:
        if visible:
            self.show()
        else:
            self.hide()

    def detach(self) -> None:
        try:
            self.details_panel.hide()
        except Exception:
            pass
        try:
            self._host.removeEventFilter(self)
        except Exception:
            pass

    def _notify_host_active(self, active: bool) -> None:
        active = bool(active)
        if self._notified_active == active:
            return
        self._notified_active = active
        fn = getattr(self._host, "_set_update_task_active", None)
        if callable(fn):
            try:
                fn(active)
            except Exception:
                pass

    # ---- theme / density -------------------------------------------------
    def theme_colors(self) -> dict:
        c = getattr(self._host, "colors", None)
        out = dict(c) if isinstance(c, dict) and c else {}
        try:
            pal = self.palette()
            if "accent" not in out:
                out["accent"] = pal.color(QPalette.Highlight).name()
            if "text" not in out:
                out["text"] = pal.color(QPalette.WindowText).name()
            if "panel" not in out:
                out["panel"] = pal.color(QPalette.Window).name()
            if "border" not in out:
                out["border"] = pal.color(QPalette.Mid).name()
        except Exception:
            pass
        return out

    def theme_color(self, key: str, fallback: str = "") -> str:
        return str(self.theme_colors().get(key) or fallback)

    def _sync_theme(self) -> None:
        colors = self.theme_colors()
        self._last_colors = dict(colors)
        self.details_panel.apply_theme(colors)
        self.status_item.progress_line.set_colors(colors)

    def _apply_theme_if_needed(self) -> None:
        colors = self.theme_colors()
        if colors != self._last_colors:
            self._sync_theme()
        else:
            self.status_item.progress_line.set_colors(colors)

    def _density_for_width(self, width) -> str:
        try:
            w = int(width or 0)
        except Exception:
            w = 0
        if w >= 880:
            return "normal"
        if w >= 600:
            return "compact"
        return "minimal"

    def _apply_density(self, width=None) -> None:
        if width is None:
            try:
                width = self._host.width()
            except Exception:
                width = 0
        self._density = self._density_for_width(width)
        self.status_item.set_density(self._density)
        self._sync_inline_cancel()

    def apply_density(self, width=None) -> None:
        self._apply_density(width)

    def _sync_inline_cancel(self) -> None:
        view = self._view or {}
        show = bool(self._active and view.get("show_cancel") and self._density == "normal")
        try:
            self.inline_cancel.setVisible(show)
            if show:
                self.inline_cancel.setEnabled(bool(view.get("cancel_enabled", True)))
                label = _t("取消后台下载", "Cancel background download")
                self.inline_cancel.setAccessibleName(label)
                self.inline_cancel.setToolTip(label)
            self.slot.updateGeometry()
        except Exception:
            pass

    # ---- rendering -------------------------------------------------------
    def _fallback_status(self, view: dict) -> dict:
        state = str(view.get("state") or "")
        summary = str(view.get("summary") or "")
        detail = str(view.get("detail") or "")
        progress = view.get("progress")
        if state == "ready":
            icon, tone, full, compact, minimal = "↑", "ok", summary, _t("↑ 可安装", "↑ Ready"), "↑"
        elif state == "failed":
            icon, tone, full, compact, minimal = "!", "error", summary, _t("! 失败", "! Failed"), "!"
        elif state == "cancelled":
            icon, tone, full, compact, minimal = "×", "weak", summary, _t("× 已取消", "× Cancelled"), "×"
        elif state == "deferred":
            icon, tone, full, compact, minimal = "⏸", "warn", summary, _t("⏸ 等待", "⏸ Waiting"), "⏸"
        elif progress is not None:
            icon, tone = "↓", "accent"
            pct = max(0, min(100, int(progress)))
            ver = str(view.get("version") or view.get("target_version") or "")
            full = ("%s %s %d%%" % (icon, ver, pct)).strip()
            compact = "%s %d%%" % (icon, pct)
            minimal = icon
        else:
            icon, tone = "⟳", "accent"
            full = summary or _t("⟳ 正在检查更新…", "⟳ Checking…")
            compact, minimal = full, icon
        return {"icon": icon, "tone": tone, "text_full": full, "text_compact": compact, "text_minimal": minimal,
                "accessible": summary or full, "summary": summary, "detail": detail,
                "tooltip": (summary + ("\n" + detail if detail else "")).strip(),
                "progress": progress, "indeterminate": bool(view.get("indeterminate", False)), "show_line": progress is not None or bool(view.get("indeterminate", False))}

    def render(self, view: dict) -> None:
        "ZH: 用同一任务快照渲染状态栏任务项与详情层；不主动显示详情、不激活窗口、不抢焦点。 EN: Render both the status-bar task item and details panel from one task snapshot; never auto-opens details, activates the window or steals focus."
        self._view = dict(view or {})
        self._apply_theme_if_needed()
        self._apply_density()
        status = dict(self._view.get("status") or {})
        if not status:
            status = self._fallback_status(self._view)
        self.status_item.set_view(self._view, status)
        self._sync_inline_cancel()
        self._render_details(self._view)
        try:
            self.slot.updateGeometry()
        except Exception:
            pass

    def _render_details(self, view: dict) -> None:
        panel = self.details_panel
        labels = view.get("labels") or {}
        status = view.get("status") or {}
        summary = str(view.get("summary") or "")
        detail = str(view.get("detail") or "")
        panel.lbl_summary.setText(summary)
        panel.lbl_detail.setText(detail)
        icon = str(status.get("icon") or "")
        panel.lbl_icon.setText(icon)
        panel.lbl_icon.setVisible(bool(icon))
        panel.setAccessibleName(summary)
        panel.setAccessibleDescription(detail)
        mapping = (
            ("btn_install", "show_install", "install"),
            ("btn_later", "show_later", "later"),
            ("btn_open_folder", "show_open", "open"),
            ("btn_cancel", "show_cancel", "cancel"),
            ("btn_retry", "show_retry", "retry"),
            ("btn_dismiss", "show_dismiss", "dismiss"),
            ("btn_open_window", "show_open_window", "open_window"),
        )
        for attr, flag, label_key in mapping:
            btn = getattr(panel, attr)
            visible = bool(view.get(flag))
            if attr == "btn_open_window" and "show_open_window" not in view:
                visible = True
            btn.setVisible(visible)
            if visible:
                text = str(labels.get(label_key) or "")
                if text:
                    btn.setText(text)
                    btn.setAccessibleName(text)
                    btn.setToolTip(text)
        panel.btn_cancel.setEnabled(bool(view.get("cancel_enabled", True)))
        panel.btn_retry.setEnabled(bool(view.get("retry_enabled", True)))
        close_label = str(labels.get("close_details") or _t("关闭详情", "Close details"))
        panel.btn_close.setAccessibleName(close_label)
        panel.btn_close.setToolTip(close_label)
        details_visible = bool(view.get("details_visible", bool(view.get("details_open") or view.get("prompt_visible"))))
        if details_visible:
            panel.setVisible(True)
            self._position_details()
            try:
                panel.raise_()
            except Exception:
                pass
            self._wire_tab_order()
        else:
            panel.hide()

    def _wire_tab_order(self) -> None:
        try:
            chain = [self.status_item]
            if self.inline_cancel.isVisible():
                chain.append(self.inline_cancel)
            panel = self.details_panel
            for btn in (panel.btn_open_folder, panel.btn_open_window, panel.btn_later, panel.btn_install,
                        panel.btn_cancel, panel.btn_retry, panel.btn_dismiss, panel.btn_close):
                if btn.isVisible():
                    chain.append(btn)
            for a, b in zip(chain, chain[1:]):
                QWidget.setTabOrder(a, b)
        except Exception:
            pass

    def _position_details(self) -> None:
        "ZH: 将详情层锚定在状态栏上方右侧（不再底部居中覆盖）；窗口内钳制。 EN: Anchor the details panel at bottom-right above the status bar (never bottom-centre overlay); clamp inside the host."
        host = self._host
        panel = getattr(self, "details_panel", None)
        if host is None or panel is None:
            return
        try:
            hw = max(1, int(host.width()))
            hh = max(1, int(host.height()))
            w = max(300, min(460, hw - 24))
            panel.setFixedWidth(w)
            panel.adjustSize()
            h = max(120, int(panel.sizeHint().height()))
            h = min(h, max(120, hh - 60))
            sb = getattr(host, "statusbar", None)
            if sb is not None and sb.isVisible():
                top = int(sb.mapTo(host, QPoint(0, 0)).y())
                bottom = top - 8
            else:
                bottom = hh - 8
            y = max(8, min(bottom - h, hh - h - 8))
            x = max(8, hw - w - 12)
            panel.setGeometry(x, y, w, h)
        except Exception:
            pass

    def place(self) -> None:
        "ZH: 兼容入口：仅重排详情层位置，不再把任务条悬浮在底部中央。 EN: Compatibility entry: repositions the details panel only; never floats a strip at the bottom centre."
        self._position_details()

    # ---- UI callbacks ----------------------------------------------------
    def _on_status_clicked(self) -> None:
        self.details_clicked.emit()

    def _on_close_requested(self) -> None:
        try:
            self.details_panel.hide()
        except Exception:
            pass
        self.details_closed.emit()

    def request_close_details(self) -> None:
        self._on_close_requested()

    def current_view(self) -> dict:
        return dict(self._view)

    def current_summary(self) -> str:
        return str(self._view.get("summary") or "")

    def build_context_menu(self):
        return self.status_item.build_context_menu()

    def is_non_modal(self) -> bool:
        "ZH: 语义检查：状态栏任务项与详情层均非模态、非独立窗口。 EN: Semantic check: both task item and details panel are non-modal and never separate windows."
        return bool(self.windowModality() == Qt.NonModal and not self.isWindow()
                    and self.details_panel.windowModality() == Qt.NonModal and not self.details_panel.isWindow())

    def eventFilter(self, obj, event):
        "ZH: 宿主尺寸变化时仅重排已打开的详情层；不再重排悬浮任务条。 EN: Reposition only the open details panel when the host resizes; never re-anchor a floating strip."
        try:
            if obj is self._host and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Move):
                if self._active:
                    self._apply_density()
                try:
                    if self.details_panel.isVisible():
                        QTimer.singleShot(0, self._position_details)
                except Exception:
                    pass
        except Exception:
            pass
        return super().eventFilter(obj, event)


class BackgroundUpdateCoordinator(QObject):
    """ZH: download_ask 后台自动下载协调器；UI 线程轮询状态机，下载/签名复核在线程中，交互只通过非模态底栏与主窗口既有确认/交接方法。
    EN: Coordinator for download_ask background auto-download. The state machine polls on the UI thread, streaming download/verification run on a worker, and interaction uses only the non-modal strip plus the host's existing confirm/handoff methods."""

    def __init__(self, host: QWidget, *, service: Any = None, policy: Any = None, cache_root: Any = None,
                 timer_interval_ms: int = 200, auto_timer: bool = True, now_fn: Any = None, strip: Optional[UpdateActivityStrip] = None):
        super().__init__(host)
        self.host = host
        self._service_override = service
        self._policy_override = policy
        self._cache_root = Path(cache_root) if cache_root is not None else None
        self._now = now_fn or time.time
        self._lock = threading.RLock()
        self._shutdown = False
        self._state = "idle"
        self._check_seen = False
        self._armed = False
        self._check_consumed = False
        self._saw_checking = False
        self._armed_at = 0.0
        self._auto_pending = False
        self._pending_target: Optional[dict] = None
        self._pending_context: Any = None
        self._deferred_reason = ""
        self._download: Optional[dict] = None
        self._plan: Optional[dict] = None
        self._ticket: Any = None
        self._plan_identity = ""
        self._ready_context: Any = None
        self._path = ""
        self._prompt_shown = False
        self._details_open = False
        self._handoff_notice = None
        self._prompt_dismissed = False
        self._prompt_auto_shown = False
        self._cancelled_at = 0.0
        self._last_version = ""
        self._last_download_info: dict = {}
        self._last_view: Optional[dict] = None
        self._starts = 0
        self._failed_identity: Any = None
        self._cancelled_identity: Any = None
        self._error = ""
        self._error_code = ""
        self._skip_reason = ""
        self._last_error = ""
        self._guard = ""
        self._strip = strip if strip is not None else UpdateActivityStrip(host)
        self._strip.install_clicked.connect(self._on_install_clicked)
        self._strip.later_clicked.connect(self._on_later_clicked)
        self._strip.open_folder_clicked.connect(self._on_open_folder_clicked)
        self._strip.cancel_clicked.connect(self._on_cancel_clicked)
        self._strip.retry_clicked.connect(self._on_retry_clicked)
        self._strip.dismiss_clicked.connect(self._on_dismiss_clicked)
        self._strip.details_clicked.connect(self._on_details_clicked)
        self._strip.details_closed.connect(self._on_details_closed)
        self._strip.open_window_clicked.connect(self._on_open_window_clicked)
        self._timer = QTimer(self)
        self._timer.setInterval(max(10, int(timer_interval_ms)))
        self._timer.timeout.connect(self._on_timer)
        if auto_timer:
            self._timer.start()

    # ---- host adapters ----------------------------------------------------
    def _svc(self):
        return self._service_override if self._service_override is not None else getattr(self.host, "software", None)

    def _policy(self):
        return self._policy_override if self._policy_override is not None else getattr(self.host, "update_policy", None)

    def _cache_root_path(self) -> Path:
        if self._cache_root is not None:
            return self._cache_root
        root = getattr(self.host, "_cache_root", None)
        if root is not None:
            return Path(root)
        try:
            from PySide6.QtCore import QStandardPaths
            loc = QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
            if loc:
                return Path(loc)
        except Exception:
            pass
        return Path.home() / ".arrayreader"

    def _download_dir(self) -> Path:
        return self._cache_root_path() / "software_downloads"

    def _decision(self):
        svc = self._svc()
        if svc is None:
            return None
        try:
            comps = getattr(self.host, "components", None)
            installed = comps.installed_versions() if comps is not None and hasattr(comps, "installed_versions") else {}
            return svc.decision(installed)
        except Exception:
            return None

    def _target_now(self):
        dec = self._decision()
        if isinstance(dec, dict) and dec.get("state") == "update_available" and isinstance(dec.get("target"), dict):
            return dec["target"]
        return None

    def _is_installer_target(self, target) -> bool:
        "ZH: 仅 Windows 正式安装版且目标资产为 exe-installer 时才自动后台下载。 EN: Auto background download only for formal Windows installer targets with an exe-installer asset."
        try:
            asset = (target or {}).get("_asset") or {}
            svc = self._svc()
            pinfo = getattr(svc, "platform_info", {}) or {}
            return (str(asset.get("install_form", "")).casefold() == "installer"
                    and str(asset.get("os", "")).casefold() == "windows"
                    and str(pinfo.get("os", "")).casefold() == "windows"
                    and str(pinfo.get("install_form", "")).casefold() == "installer")
        except Exception:
            return False

    def _guard_reason(self) -> str:
        "ZH: 退出/安装确认/外部关闭请求等更新守卫；出现时取消后台活动，绝不抢道。 EN: Update/exit guard reasons (exit, install confirmation, external close request); background activity is cancelled instead of competing."
        h = self.host
        if getattr(h, "_closed", False):
            return "closed"
        for attr in ("_install_exit_active", "_install_exit_in_progress", "_update_close_prompting",
                     "_exit_confirm_in_progress", "_install_confirm_prompting"):
            if bool(getattr(h, attr, False)):
                return attr
        if getattr(h, "_pending_update_exit", None) is not None:
            return "pending_update_exit"
        fn = getattr(h, "_exit_new_work_locked", None)
        if callable(fn):
            try:
                if fn():
                    return "new_work_locked"
            except Exception:
                pass
        return ""

    def _busy_state(self) -> UP.CaptureBusyState:
        "ZH: 从 host 获取录制/高负载采集状态；默认保守地把任一活动采集视作高负载，只推迟不停止。 EN: Read recording/high-load state from the host; by default any active capture is conservatively treated as high-load and only deferred, never stopped."
        h = self.host
        fn = getattr(h, "update_busy_state", None)
        if callable(fn):
            try:
                val = fn()
            except Exception:
                val = None
            if isinstance(val, UP.CaptureBusyState):
                return val
            if isinstance(val, dict):
                return UP.CaptureBusyState(recording=bool(val.get("recording")),
                                           high_load_acquisition=bool(val.get("high_load_acquisition", val.get("high_load", False))),
                                           acquisition_active=bool(val.get("acquisition_active", False)),
                                           firmware_busy=bool(val.get("firmware_busy", False)))
            if isinstance(val, (tuple, list)) and len(val) >= 2:
                return UP.CaptureBusyState(recording=bool(val[0]), high_load_acquisition=bool(val[1]))
        entries_fn = getattr(h, "_exit_active_entries", None)
        if callable(entries_fn):
            try:
                entries = entries_fn() or []
            except Exception:
                entries = []
            rec = any(isinstance(e, dict) and bool(e.get("recording")) for e in entries)
            active = any(isinstance(e, dict) and str(e.get("state") or "") in
                         ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed") for e in entries)
            return UP.CaptureBusyState(recording=rec, high_load_acquisition=bool(active and not rec), acquisition_active=bool(active))
        return UP.CaptureBusyState()

    def _target_identity(self, target) -> Optional[dict]:
        if not isinstance(target, dict):
            return None
        asset = target.get("_asset") or {}
        return {
            "version": str(target.get("version") or ""),
            "channel": str(target.get("channel") or ""),
            "filename": str(asset.get("filename") or ""),
            "sha256": str(asset.get("sha256") or "").lower(),
            "bytes": int(asset.get("bytes") or 0),
            "url": str(asset.get("url") or ""),
            "install_form": str(asset.get("install_form") or ""),
            "os": str(asset.get("os") or ""),
            "arch": str(asset.get("arch") or ""),
        }

    def _current_context(self):
        "ZH: 当前策略+服务+目标身份；任何一项变化都使旧下载/计划失效。 EN: Current policy+service+target identity; any change invalidates old downloads/plans."
        svc = self._svc()
        if svc is None:
            return None
        pol = self._policy()
        dec = self._decision() or {}
        target = dec.get("target") if dec.get("state") == "update_available" else None
        emode = ""
        eallow = False
        eauto = False
        econfirm = False
        try:
            gen = int(pol.generation()) if pol is not None else -1
        except Exception:
            gen = -1
        if pol is not None:
            try:
                eff = pol.effective()
                emode = str(eff.mode)
                eallow = bool(eff.allow_network)
                eauto = bool(getattr(eff, "auto_download", False))
                econfirm = bool(getattr(eff, "needs_confirmation", False))
            except Exception:
                pass
        return {
            "source": str(getattr(svc, "source", "") or ""),
            "channel": str(getattr(svc, "channel", "") or ""),
            "source_mode": str(getattr(svc, "source_mode", "") or ""),
            "allow_network": bool(getattr(svc, "allow_network", False)),
            "policy_generation": gen,
            "policy_mode": emode,
            "policy_allow": eallow,
            "policy_auto": eauto,
            "policy_needs_confirmation": econfirm,
            "target": self._target_identity(target),
            "catalog_sequence": int(dec.get("max_seen_sequence", 0) or 0),
            "decision_state": str(dec.get("state") or ""),
            "decision_expired": bool(dec.get("expired", False)),
        }

    def _auto_allowed_now(self) -> bool:
        "ZH: 当前是否允许自动后台下载（不检查 busy/guard）。 EN: Whether automatic background download is currently allowed (ignoring busy/guard)."
        pol = self._policy()
        svc = self._svc()
        if pol is None or svc is None:
            return False
        try:
            eff = pol.effective()
        except Exception:
            return False
        if str(eff.mode) not in (UP.MODE_DOWNLOAD_ASK, UP.MODE_UPDATE_ON_EXIT):
            return False
        if not bool(eff.allow_network) or not bool(getattr(eff, "auto_download", False)):
            return False
        try:
            plan = pol.auto_download_plan(UP.CaptureBusyState())
        except Exception:
            return False
        return bool(plan.allowed)

    def _policy_invalidate(self, reason: str) -> None:
        pol = self._policy()
        if pol is not None:
            try:
                pol.invalidate_plan(str(reason or "background_invalidated"))
            except Exception:
                pass

    def _invalidate_plan_policy(self, reason: str) -> None:
        "ZH: 撤销策略层待安装计划票据；本地计划/票据字段由调用方清理，避免遗留可复用计划。 EN: Revoke the policy-level pending install plan ticket; callers clear local plan/ticket fields so no stale plan stays reusable."
        self._policy_invalidate(reason)

    # ---- public control ---------------------------------------------------
    def note_startup_check_started(self, *, accepted: Any = None) -> bool:
        """ZH: 主窗口在启动检查请求发出后调用（最多生效一次）。accepted=False 且检查确实未开始时不武装；若检查仍在运行（合并）则继续等待其完成。
        EN: Called by the main window after issuing the startup check (effective at most once). With accepted=False and no check running it stays idle; if a check is still running (coalesced) it waits for that check."""
        with self._lock:
            if self._shutdown or self._check_seen:
                return False
            self._check_seen = True
            svc = self._svc()
            checking = bool(getattr(svc, "checking", False)) if svc is not None else False
            if accepted is False and not checking:
                self._armed = False
                self._check_consumed = True
                self._state = "idle"
                self._render_locked()
                return False
            self._armed = True
            self._check_consumed = False
            self._saw_checking = checking
            self._armed_at = float(self._now())
            self._state = "waiting_check"
            self._details_open = False
            self._render_locked()
            return True

    def tick(self) -> dict:
        "ZH: 推进状态机并刷新底栏（UI 线程；测试可直接调用）。 EN: Advance the state machine and refresh the strip (UI thread; tests may call directly)."
        with self._lock:
            if self._shutdown:
                return self._snapshot_locked()
            try:
                self._tick_locked()
            except Exception as exc:
                self._last_error = type(exc).__name__ + ": " + str(exc)
            try:
                self._update_strip_locked()
            except Exception as exc:
                self._last_error = type(exc).__name__ + ": " + str(exc)
            return self._snapshot_locked()

    def shutdown(self) -> None:
        "ZH: 关闭/退出守卫：停止定时器、取消在途下载、隐藏提示并撤销待安装计划；不阻塞退出，不删除已有缓存。 EN: Close/exit guard: stop timer, cancel in-flight download, hide prompt and revoke the pending plan; never blocks exit or deletes existing cache."
        with self._lock:
            if self._shutdown:
                return
            self._shutdown = True
            try:
                self._timer.stop()
            except Exception:
                pass
            dl = self._download
            thread = None
            if dl is not None and dl.get("running"):
                dl["invalidated"] = True
                dl["invalid_reason"] = "shutdown"
                try:
                    dl["cancel"].set()
                except Exception:
                    pass
                thread = dl.get("thread")
            self._state = "closed"
            self._handoff_notice = None
            self._prompt_shown = False
            self._auto_pending = False
            self._policy_invalidate("background_shutdown")
            try:
                self._strip.hide()
            except Exception:
                pass
            try:
                self._strip.detach()
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            try:
                thread.join(0.6)
            except Exception:
                pass
        with self._lock:
            dl = self._download
            if dl is not None and not dl.get("running"):
                self._cleanup_download_file_locked(dl)
            self._download = None
            try:
                self._strip.hide()
            except Exception:
                pass

    def pause_for_guard(self, reason: str = "guard") -> None:
        "ZH: 主窗口可在外部关闭请求/受控退出开始前显式调用；tick 也会自动检测守卫。 EN: Optional explicit call before an external close/controlled exit; tick also detects guards automatically."
        with self._lock:
            if self._shutdown:
                return
            self._handle_guard_locked(str(reason or "guard"))

    def ready_plan(self) -> Optional[dict]:
        "ZH: 返回当前已下载并通过核验的计划副本（ready/later），供更新窗口/安装提示复用；不触发安装。 EN: Return a copy of the current downloaded, verified plan (ready/later) for the update window/install prompt; never installs."
        with self._lock:
            return dict(self._plan) if isinstance(self._plan, dict) else None

    def strip(self) -> UpdateActivityStrip:
        return self._strip

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> dict:
        dl = self._download or {}
        ticket_current = None
        pol = self._policy()
        if self._ticket is not None and pol is not None:
            try:
                ticket_current = bool(pol.is_plan_current(self._ticket))
            except Exception:
                ticket_current = False
        plan = self._plan or {}
        try:
            modal = QApplication.activeModalWidget() is not None
        except Exception:
            modal = False
        return {
            "state": self._state,
            "armed": bool(self._armed),
            "check_seen": bool(self._check_seen),
            "check_consumed": bool(self._check_consumed),
            "auto_pending": bool(self._auto_pending),
            "deferred_reason": self._deferred_reason,
            "prompt_shown": bool(self._prompt_shown),
            "prompt_visible": bool(self._prompt_visible_locked()),
            "prompt_dismissed": bool(self._prompt_dismissed),
            "details_open": bool(self._details_visible_locked() or (getattr(self._strip, "details_panel", None) is not None and self._strip.details_panel.isVisible())),
            "started_count": int(self._starts),
            "target_version": str((self._pending_target or {}).get("version") or plan.get("version") or self._last_version or ""),
            "progress": int(dl.get("progress", 0) or 0),
            "received": int(dl.get("received", 0) or 0),
            "total": int(dl.get("total", 0) or 0),
            "rate_bps": float(dl.get("rate_bps", 0.0) or 0.0),
            "phase": str(dl.get("phase", "") or ""),
            "cancel_requested": bool(dl.get("cancel_requested", False)),
            "error": self._error,
            "error_code": self._error_code,
            "plan_identity": str(plan.get("identity") or self._plan_identity or ""),
            "ready_path": str(plan.get("installer_path") or self._path or ""),
            "ticket_current": ticket_current,
            "policy_generation": int(self._current_context().get("policy_generation", -1)) if self._current_context() else -1,
            "strip_visible": bool(self._strip.isVisible()),
            "status_item_visible": bool(getattr(self._strip, "status_item", None) is not None and self._strip.status_item.isVisible()),
            "strip_active": bool(self._strip.is_active()),
            "strip_parent_is_host": bool(self._strip.parentWidget() is self.host),
            "strip_parent_is_statusbar": bool(getattr(getattr(self.host, "statusbar", None), "isAncestorOf", lambda _w: False)(self._strip)),
            "status_item_parent_is_statusbar": bool(getattr(getattr(self.host, "statusbar", None), "isAncestorOf", lambda _w: False)(getattr(self._strip, "status_item", None))),
            "strip_modal": bool(self._strip.windowModality() != Qt.NonModal),
            "details_panel_visible": bool(getattr(getattr(self._strip, "details_panel", None), "isVisible", lambda: False)()),
            "status_text": str(((self._last_view or {}).get("status") or {}).get("text_full") or ""),
            "status_text_compact": str(((self._last_view or {}).get("status") or {}).get("text_compact") or ""),
            "status_text_minimal": str(((self._last_view or {}).get("status") or {}).get("text_minimal") or ""),
            "status_accessible": str(((self._last_view or {}).get("status") or {}).get("accessible") or ""),
            "status_icon": str(((self._last_view or {}).get("status") or {}).get("icon") or ""),
            "status_tone": str(((self._last_view or {}).get("status") or {}).get("tone") or ""),
            "status_mode": str(getattr(self._strip, "_density", "")),
            "indeterminate": bool(((self._last_view or {}).get("status") or {}).get("indeterminate", False)),
            "total_known": bool(int(dl.get("total", 0) or 0) > 0),
            "version": str((self._last_view or {}).get("version") or plan.get("version") or self._last_version or ""),
            "handoff_state": str(getattr(self.host, "_update_handoff_state", "") or ""),
            "handoff_notice": str(getattr(self.host, "_update_handoff_notice_text", "") or ""),
            "active_modal": bool(modal),
            "guard": self._guard,
            "shutdown": bool(self._shutdown),
            "skip_reason": self._skip_reason,
            "last_error": self._last_error,
        }

    # ---- state machine ----------------------------------------------------
    def _on_timer(self) -> None:
        self.tick()

    def _tick_locked(self) -> None:
        if self._shutdown:
            return
        self._guard = self._guard_reason()
        if self._guard == "closed":
            self.shutdown()
            return
        if self._state == "installing":
            return
        if self._guard:
            self._handle_guard_locked(self._guard)
            return
        dl = self._download
        if dl is not None:
            if dl.get("running"):
                if dl.get("invalidated"):
                    return
                ctx_now = self._current_context()
                if ctx_now != dl.get("context"):
                    self._invalidate_active_locked("context_changed")
                else:
                    self._state = "verifying" if str(dl.get("phase") or "") in ("verifying", "cached", "verified") else "downloading"
                return
            self._consume_worker_result_locked(dl)
            return
        if self._state == "cancelled":
            # ZH: 取消态保留数秒供辨认与重试，然后自动回到空闲；不自动重试。 EN: Keep the cancelled status item briefly for recognition/retry, then return to idle automatically; never auto-retry.
            if self._cancelled_at and (time.monotonic() - self._cancelled_at) > 5.0:
                self._state = "idle"
                self._details_open = False
                self._prompt_shown = False
                self._cancelled_at = 0.0
            return
        if self._state in ("ready", "prompt_pending", "later"):
            if not self._ready_context_valid_locked():
                self._invalidate_ready_locked("context_changed")
                return
            if self._state in ("ready", "prompt_pending"):
                self._maybe_show_prompt_locked()
            return
        if self._state == "deferred":
            if self._auto_pending and self._auto_allowed_now() and self._context_still_pending_locked():
                busy = self._busy_state()
                plan = self._policy().auto_download_plan(busy)
                if plan.deferred:
                    self._deferred_reason = plan.reason_code
                    return
                if plan.allowed:
                    target = self._target_now()
                    if target is not None and self._is_installer_target(target):
                        self._start_download_locked(target)
                        return
            if not self._auto_allowed_now() or not self._context_still_pending_locked():
                self._auto_pending = False
                self._state = "idle"
                self._pending_target = None
                self._pending_context = None
            return
        if self._armed and not self._check_consumed:
            svc = self._svc()
            if svc is None:
                self._armed = False
                self._check_consumed = True
                self._state = "idle"
                return
            checking = bool(getattr(svc, "checking", False))
            if checking:
                self._saw_checking = True
            last_trigger = str(getattr(svc, "last_trigger", "") or "")
            if (not checking) and (self._saw_checking or last_trigger in ("startup", "manual")):
                self._armed = False
                self._check_consumed = True
                self._saw_checking = False
                self._consider_auto_download_locked()
                return
            if not checking and not self._saw_checking and last_trigger not in ("startup", "manual") and (float(self._now()) - self._armed_at) > 20.0:
                self._armed = False
                self._check_consumed = True
                self._state = "idle"
                return
            return
        # No active flow; idle/later/failed/cancelled stay put unless guard/context invalidation already above.

    def _context_still_pending_locked(self) -> bool:
        if self._pending_context is None:
            return False
        cur = self._current_context()
        if cur is None or cur != self._pending_context:
            return False
        return True

    def _consider_auto_download_locked(self) -> None:
        self._skip_reason = ""
        if not self._auto_allowed_now():
            self._state = "idle"
            return
        target = self._target_now()
        if target is None:
            self._state = "idle"
            return
        if not self._is_installer_target(target):
            self._state = "idle"
            self._skip_reason = "not_installer_asset"
            return
        busy = self._busy_state()
        plan = self._policy().auto_download_plan(busy)
        if plan.deferred:
            self._auto_pending = True
            self._pending_target = target
            self._pending_context = self._current_context()
            self._deferred_reason = plan.reason_code
            self._state = "deferred"
            return
        if not plan.allowed:
            self._state = "idle"
            return
        self._start_download_locked(target)

    def _ready_context_valid_locked(self) -> bool:
        if self._ready_context is None:
            return False
        cur = self._current_context()
        if cur is None or cur != self._ready_context:
            return False
        if cur.get("decision_expired"):
            return False
        dec = self._decision() or {}
        if dec.get("state") != "update_available" or dec.get("expired"):
            return False
        if self._plan_expired(self._plan):
            return False
        return True

    def _plan_expired(self, plan) -> bool:
        "ZH: 计划目录过期即失效；不信任本地假进度/旧缓存。 EN: An expired catalog in the plan invalidates it; no stale cache is trusted."
        if not isinstance(plan, dict):
            return False
        exp = _parse_utc(plan.get("catalog_expires_at"))
        if exp is not None and exp <= datetime.fromtimestamp(float(self._now()), tz=timezone.utc):
            return True
        svc = self._svc()
        try:
            svc_now = float(svc.now()) if svc is not None and callable(getattr(svc, "now", None)) else None
        except Exception:
            svc_now = None
        if svc_now is not None and exp is not None and exp <= datetime.fromtimestamp(svc_now, tz=timezone.utc):
            return True
        return False

    def _maybe_show_prompt_locked(self) -> None:
        if self._state not in ("ready", "prompt_pending"):
            return
        if self._plan is None:
            self._state = "idle"
            return
        pol = self._policy()
        if self._ticket is not None and pol is not None:
            try:
                if not pol.is_plan_current(self._ticket):
                    self._invalidate_ready_locked("plan_revoked")
                    return
            except Exception:
                pass
        ident = self._plan_identity or str(self._plan.get("identity") or "")
        prompted = getattr(self.host, "_update_prompted_identities", None)
        if ident and isinstance(prompted, set) and ident in prompted:
            self._mark_later_locked()
            return
        # ZH: 用户正在操作模态框/安装确认时绝不叠提示；等事件循环空闲后再显示。 EN: Never stack the prompt over a modal the user is using; show it after modal closes.
        try:
            active_modal = QApplication.activeModalWidget() is not None
        except Exception:
            active_modal = False
        if active_modal:
            self._state = "prompt_pending"
            self._prompt_shown = False
            return
        self._state = "ready"
        self._prompt_shown = True

    def _start_download_locked(self, target) -> None:
        svc = self._svc()
        if svc is None:
            self._state = "idle"
            return
        asset = target.get("_asset") or {}
        if not isinstance(asset, dict) or not asset:
            self._state = "idle"
            return
        dest = self._download_dir()
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._state = "failed"
            self._error = type(exc).__name__ + ": " + str(exc)
            self._error_code = "cache_dir"
            self._failed_identity = self._current_context()
            return
        filename = str(asset.get("filename") or "")
        existed = bool(filename and (dest / filename).is_file())
        ctx = self._current_context()
        cancel = threading.Event()
        dl = {
            "running": True, "cancel": cancel, "cancel_requested": False, "invalidated": False,
            "invalid_reason": "", "phase": "connecting", "received": 0, "total": int(asset.get("bytes") or 0),
            "progress": 0, "rate_bps": 0.0, "samples": deque(maxlen=48), "path": "", "plan": None,
            "error": "", "code": "", "context": ctx, "existed_before": existed, "thread": None,
            "version": str(target.get("version") or ""),
        }
        self._download = dl
        self._state = "downloading"
        self._handoff_notice = None
        self._details_open = False
        self._prompt_dismissed = False
        self._prompt_auto_shown = False
        self._cancelled_at = 0.0
        self._last_version = str(target.get("version") or "")
        self._last_download_info = {}
        self._starts += 1
        self._auto_pending = False
        self._pending_target = None
        self._pending_context = None
        self._plan = None
        self._ticket = None
        self._plan_identity = ""
        self._ready_context = None
        self._path = ""
        self._prompt_shown = False
        self._error = ""
        self._error_code = ""
        self._failed_identity = None
        self._cancelled_identity = None
        thread = threading.Thread(target=self._download_worker, args=(dl, svc, asset, dest, target),
                                  name="BackgroundSoftwareDownload", daemon=True)
        dl["thread"] = thread
        thread.start()

    def _download_worker(self, dl: dict, svc, asset: dict, dest: Path, target: dict) -> None:
        cancel = dl["cancel"]
        lock = self._lock

        def progress(done, total):
            now = time.monotonic()
            try:
                done_i = max(0, int(done))
                total_i = max(0, int(total))
            except Exception:
                return
            with lock:
                dl["received"] = done_i
                dl["total"] = total_i
                dl["progress"] = int(done_i * 100 / max(1, total_i)) if total_i > 0 else 0
                dl["phase"] = "downloading"
                samples = dl["samples"]
                samples.append((now, done_i))
                while len(samples) > 2 and now - samples[0][0] > 1.5:
                    samples.popleft()
                if len(samples) >= 2 and now > samples[0][0]:
                    dl["rate_bps"] = max(0.0, (done_i - samples[0][1]) / max(1e-6, now - samples[0][0]))

        def phase(name):
            with lock:
                dl["phase"] = str(name or "")

        class _Abort(Exception):
            def __init__(self, code, message):
                super().__init__(message)
                self.code = code

        try:
            path = svc.download_asset(asset, dest, progress=progress, cancel=cancel, phase=phase)
            with lock:
                dl["path"] = str(path)
                if cancel.is_set():
                    raise _Abort("cancelled", "download cancelled")
                if dl.get("invalidated"):
                    raise _Abort("stale", str(dl.get("invalid_reason") or "background download invalidated"))
                dl["phase"] = "verifying"
            try:
                from .. import update_handoff as UH
                plan = UH.build_install_plan(svc, path, cache_dir=dest)
            except Exception as exc:
                raise _Abort(str(getattr(exc, "code", "") or "verify_failed"),
                             str(exc) or type(exc).__name__) from exc
            with lock:
                if cancel.is_set():
                    raise _Abort("cancelled", "download cancelled")
                if dl.get("invalidated"):
                    raise _Abort("stale", str(dl.get("invalid_reason") or "background download invalidated"))
                dl["plan"] = plan
                dl["phase"] = "verified"
                dl["running"] = False
        except Exception as exc:
            code = str(getattr(exc, "code", "") or "")
            with lock:
                dl["running"] = False
                dl["error"] = str(exc) or type(exc).__name__
                dl["code"] = code or type(exc).__name__
                dl["phase"] = "cancelled" if code == "cancelled" else "failed"

    def _consume_worker_result_locked(self, dl: dict) -> None:
        if dl is not self._download:
            return
        try:
            self._last_download_info = {"received": int(dl.get("received", 0) or 0),
                                        "total": int(dl.get("total", 0) or 0),
                                        "rate_bps": float(dl.get("rate_bps", 0.0) or 0.0)}
        except Exception:
            self._last_download_info = {}
        self._download = None
        if dl.get("invalidated"):
            self._cleanup_download_file_locked(dl)
            self._invalidate_plan_policy(str(dl.get("invalid_reason") or "background_invalidated"))
            self._state = "invalidated"
            self._error = ""
            self._error_code = ""
            return
        if dl.get("error"):
            code = str(dl.get("code") or "")
            self._cleanup_download_file_locked(dl)
            self._error = str(dl.get("error") or code or "failed")
            self._error_code = code or "failed"
            if code == "cancelled" or dl.get("cancel_requested"):
                self._state = "cancelled"
                self._cancelled_identity = dl.get("context")
                self._cancelled_at = time.monotonic()
                self._error = ""
                self._error_code = ""
            elif code in INVALIDATING_PLAN_CODES:
                self._invalidate_plan_policy(code)
                self._state = "invalidated"
            else:
                self._state = "failed"
                self._failed_identity = dl.get("context")
            return
        plan = dl.get("plan")
        if not isinstance(plan, dict):
            self._cleanup_download_file_locked(dl)
            self._state = "failed"
            self._error = "missing install plan after verification"
            self._error_code = "plan_missing"
            self._failed_identity = dl.get("context")
            return
        if dl.get("context") != self._current_context():
            self._cleanup_download_file_locked(dl)
            self._invalidate_plan_policy("context_changed")
            self._state = "invalidated"
            return
        if self._plan_expired(plan):
            self._cleanup_download_file_locked(dl)
            self._invalidate_plan_policy("catalog_expired")
            self._state = "invalidated"
            return
        ident = str(plan.get("identity") or plan.get("asset_sha256") or "")
        version = str(plan.get("version") or dl.get("version") or "")
        ticket = None
        pol = self._policy()
        svc = self._svc()
        if pol is not None:
            try:
                ticket = pol.issue_plan({
                    "identity": ident, "version": version,
                    "source": str(getattr(svc, "source", "") or ""),
                    "channel": str(getattr(svc, "channel", "") or ""),
                    "sha256": str(plan.get("asset_sha256") or ""),
                }, purpose="install_prompt", version=version)
            except Exception as exc:
                self._last_error = type(exc).__name__ + ": " + str(exc)
                ticket = None
        if ticket is None:
            self._cleanup_download_file_locked(dl)
            self._state = "failed"
            self._error = _t("无法登记待安装计划", "Could not register the pending install plan")
            self._error_code = "plan_ticket_failed"
            self._failed_identity = dl.get("context")
            return
        self._plan = dict(plan)
        self._ticket = ticket
        self._plan_identity = ident
        self._ready_context = dl.get("context")
        self._path = str(plan.get("installer_path") or dl.get("path") or "")
        self._state = "ready"
        self._prompt_shown = False
        self._prompt_dismissed = False
        self._prompt_auto_shown = False
        self._cancelled_at = 0.0
        self._last_version = version
        self._auto_pending = False
        self._error = ""
        self._error_code = ""
        self._details_open = False
        self._maybe_show_prompt_locked()

    def _cleanup_download_file_locked(self, dl: dict) -> None:
        "ZH: 只删除本次新建、且未交付为可安装结果的缓存文件；预先存在的缓存永不删除。 EN: Delete only a cache file newly created by this attempt and never delivered as installable; pre-existing cache is never deleted."
        if not isinstance(dl, dict) or dl.get("existed_before"):
            return
        path = str(dl.get("path") or "")
        if not path and isinstance(dl.get("plan"), dict):
            path = str(dl["plan"].get("installer_path") or "")
        if not path:
            return
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass

    def _invalidate_active_locked(self, reason: str) -> None:
        dl = self._download
        if dl is not None and dl.get("running"):
            dl["invalidated"] = True
            dl["invalid_reason"] = str(reason or "invalidated")
            try:
                dl["cancel"].set()
            except Exception:
                pass
        self._invalidate_plan_policy(reason)
        self._auto_pending = False
        self._pending_target = None
        self._pending_context = None
        self._prompt_shown = False
        self._details_open = False
        self._handoff_notice = None
        self._state = "invalidated"

    def _invalidate_ready_locked(self, reason: str) -> None:
        self._invalidate_plan_policy(reason)
        self._plan = None
        self._ticket = None
        self._plan_identity = ""
        self._path = ""
        self._ready_context = None
        self._auto_pending = False
        self._pending_target = None
        self._pending_context = None
        self._prompt_shown = False
        self._details_open = False
        self._handoff_notice = None
        self._state = "invalidated"

    def _handle_guard_locked(self, guard: str) -> None:
        if self._state == "installing":
            return
        if self._handoff_notice is not None:
            # ZH: 主窗口驱动的复用/待确认提示不受退出守卫重置；守卫结束后继续保留直到宿主清除或关闭。 EN: Host-driven reuse/pending notices survive guard resets until the host clears them or closes.
            return
        self._guard = guard
        if self._download is not None and self._download.get("running"):
            self._invalidate_active_locked("guard_" + guard)
            return
        if self._state == "waiting_check":
            self._armed = False
            self._check_consumed = True
            self._state = "idle"
            self._details_open = False
            return
        if self._state == "deferred":
            self._auto_pending = False
            self._pending_target = None
            self._pending_context = None
            self._state = "idle"
            return
        if self._state in ("ready", "prompt_pending"):
            # ZH: 守卫出现时隐藏提示但保留已下载缓存；撤销待安装计划，用户之后可从更新窗口安装。 EN: Hide the prompt during the guard but retain the downloaded cache; revoke the pending plan so the update window may install later.
            self._invalidate_plan_policy("guard_" + guard)
            self._ticket = None
            self._plan = None
            self._plan_identity = ""
            self._prompt_shown = False
            self._details_open = False
            self._state = "later"
            return

    def _mark_later_locked(self) -> None:
        ident = self._plan_identity or str((self._plan or {}).get("identity") or "")
        plan = self._plan or {}
        version = str(plan.get("version") or self._pending_target and (self._pending_target or {}).get("version") or "")
        pol = self._policy()
        if pol is not None:
            try:
                pol.note_user_deferred(version)
            except Exception:
                pass
        if ident:
            prompted = getattr(self.host, "_update_prompted_identities", None)
            if isinstance(prompted, set):
                prompted.add(ident)
        self._ticket = None
        self._prompt_shown = False
        self._prompt_dismissed = True
        self._details_open = False
        self._auto_pending = False
        self._state = "later"

    # ---- UI actions -------------------------------------------------------
    def _prompt_visible_locked(self) -> bool:
        "ZH: 校验成功且策略允许时的一次性“立即安装/稍后”提示是否应显示（用户关闭后不再自动弹出）。 EN: Whether the one-time verified Install now/Later prompt should be visible (never auto-reopens after the user closes it)."
        return bool(self._state == "ready" and self._prompt_shown and not self._prompt_dismissed)

    def _details_visible_locked(self) -> bool:
        "ZH: 详情层可见 = 用户主动打开或一次性完成提示；两者都绑定同一任务。 EN: Details are visible when opened by the user or by the one-time ready prompt; both bind to the same task."
        return bool(self._details_open or self._prompt_visible_locked())

    def _on_details_clicked(self) -> None:
        "ZH: 单击/键盘/右键打开或关闭详情；关闭只隐藏详情，不取消下载或安装。 EN: Mouse/keyboard/context opens or closes details; closing only hides details and never cancels the download or install."
        with self._lock:
            if self._details_visible_locked():
                self._details_open = False
                self._prompt_dismissed = True
            else:
                self._details_open = True
                self._prompt_dismissed = False
            self._render_locked()

    def _on_details_closed(self) -> None:
        "ZH: 关闭详情层：只清显示标志并抑制本次完成提示再次自动弹出；不取消任务、不改状态机。 EN: Details closed: only clear visibility and suppress re-showing this completion prompt; never cancels the task or changes the state machine."
        with self._lock:
            self._details_open = False
            if self._state in ("ready", "prompt_pending", "later"):
                self._prompt_dismissed = True
            self._render_locked()

    def _on_open_window_clicked(self) -> None:
        "ZH: 从详情进入既有软件更新窗口；先关闭详情，任务保持原状。 EN: Enter the existing Software Updates dialog from details; close details first and leave the task unchanged."
        with self._lock:
            self._details_open = False
            if self._handoff_notice is not None and str((self._handoff_notice or {}).get("state") or "") not in ("confirming", "confirming_slow", "withdrawing", "withdrawing_slow"):
                self._handoff_notice = None
            if self._state in ("ready", "prompt_pending"):
                self._prompt_dismissed = True
            self._render_locked()
        fn = getattr(self.host, "_open_software_updates", None)
        if callable(fn):
            try:
                fn()
            except Exception as exc:
                with self._lock:
                    self._last_error = type(exc).__name__ + ": " + str(exc)

    def _on_later_clicked(self) -> None:
        with self._lock:
            if self._state not in ("ready", "prompt_pending", "later"):
                return
            self._mark_later_locked()
            self._details_open = False
            self._prompt_dismissed = True
            self._render_locked()

    def _on_open_folder_clicked(self) -> None:
        with self._lock:
            plan = dict(self._plan) if isinstance(self._plan, dict) else None
        if not plan:
            return
        fn = getattr(self.host, "_open_plan_folder", None)
        if callable(fn):
            try:
                fn(plan)
            except Exception as exc:
                with self._lock:
                    self._last_error = type(exc).__name__ + ": " + str(exc)
            return
        # ZH: 不直接启动 shell；没有宿主回调时不执行任何文件/命令操作。 EN: Never spawn a shell directly; without a host callback no file/command action is taken.

    def _on_cancel_clicked(self) -> None:
        with self._lock:
            hn = self._handoff_notice or {}
            if hn and str(hn.get("state") or "") in ("confirming", "confirming_slow"):
                fn = getattr(self.host, "_cancel_pending_handoff", None)
                if callable(fn):
                    try:
                        fn(reason="user_cancel")
                    except Exception as exc:
                        self._last_error = type(exc).__name__ + ": " + str(exc)
                return
            if hn and str(hn.get("state") or "") in ("withdrawing", "withdrawing_slow"):
                fn = getattr(self.host, "_recheck_pending_handoff", None)
                if callable(fn):
                    try:
                        fn()
                    except Exception as exc:
                        self._last_error = type(exc).__name__ + ": " + str(exc)
                return
            dl = self._download
            if dl is not None and dl.get("running"):
                dl["cancel_requested"] = True
                try:
                    dl["cancel"].set()
                except Exception:
                    pass
                self._render_locked()
                return
            if self._state == "deferred":
                self._auto_pending = False
                self._cancelled_identity = self._pending_context
                self._pending_target = None
                self._pending_context = None
                self._invalidate_plan_policy("user_cancelled")
                self._cancelled_at = time.monotonic()
                self._state = "cancelled"
                self._render_locked()
                return

    def _on_retry_clicked(self) -> None:
        with self._lock:
            hn = self._handoff_notice or {}
            if hn:
                state = str(hn.get("state") or "")
                fn_name = "_recheck_pending_handoff" if state in ("confirming", "confirming_slow", "withdrawing", "withdrawing_slow") else "_retry_handoff_notice"
                fn = getattr(self.host, fn_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception as exc:
                        self._last_error = type(exc).__name__ + ": " + str(exc)
                return
            if self._state not in ("failed", "cancelled"):
                return
            if self._guard_reason():
                return
            self._error = ""
            self._error_code = ""
            self._cancelled_at = 0.0
            self._details_open = False
            if not self._auto_allowed_now():
                self._state = "idle"
                self._render_locked()
                return
            target = self._target_now()
            if target is None or not self._is_installer_target(target):
                self._state = "idle"
                self._render_locked()
                return
            busy = self._busy_state()
            plan = self._policy().auto_download_plan(busy)
            if plan.deferred:
                self._auto_pending = True
                self._pending_target = target
                self._pending_context = self._current_context()
                self._deferred_reason = plan.reason_code
                self._state = "deferred"
                self._render_locked()
                return
            if not plan.allowed:
                self._state = "idle"
                self._render_locked()
                return
            self._start_download_locked(target)
            self._render_locked()

    def _on_dismiss_clicked(self) -> None:
        with self._lock:
            if self._handoff_notice is not None:
                # ZH: 撤回未确认时不允许用“关闭”隐藏保护提示；确认后由宿主显示已取消/失败并清除。 EN: While withdrawal is unconfirmed, Dismiss must not hide the protective notice; after confirmation the host shows cancelled/failed and clears it.
                if str((self._handoff_notice or {}).get("state") or "") in ("withdrawing", "withdrawing_slow"):
                    return
                self._handoff_notice = None
                self._details_open = False
                self._render_locked()
                return
            if self._state in ("failed", "cancelled"):
                self._state = "idle"
                self._prompt_shown = False
                self._prompt_dismissed = False
                self._details_open = False
                self._error = ""
                self._error_code = ""
                self._cancelled_at = 0.0
                self._render_locked()

    def _on_install_clicked(self) -> None:
        with self._lock:
            if self._state not in ("ready", "prompt_pending", "later"):
                return
            plan = dict(self._plan) if isinstance(self._plan, dict) else None
            ticket = self._ticket
            ready_ctx = self._ready_context
            ident = self._plan_identity or str((plan or {}).get("identity") or "")
            if plan is None or self._guard_reason():
                return
            pol = self._policy()
            if ticket is not None and pol is not None:
                try:
                    if not pol.is_plan_current(ticket):
                        self._invalidate_ready_locked("plan_revoked")
                        return
                except Exception:
                    pass
            if ready_ctx is None or self._current_context() != ready_ctx or self._plan_expired(plan):
                self._invalidate_ready_locked("context_changed")
                return
        # ZH: 在 UI 线程复核签名目录/文件哈希后再进入用户主动确认；失败不启动任何安装。 EN: Re-verify signed catalog/file hash on the UI thread before user-initiated confirmation; failures never start an install.
        try:
            fresh = self._verify_plan_fresh(plan)
        except Exception as exc:
            code = str(getattr(exc, "code", "") or "verify_failed")
            with self._lock:
                if code in INVALIDATING_PLAN_CODES:
                    self._invalidate_ready_locked(code)
                else:
                    self._plan = None
                    self._ticket = None
                    self._plan_identity = ""
                    self._ready_context = None
                    self._state = "failed"
                    self._error = str(exc) or type(exc).__name__
                    self._error_code = code
                    self._invalidate_plan_policy("background_verify_failed")
            self._show_install_error(str(exc) or _t("更新文件复核失败", "Update verification failed"))
            return
        confirm = getattr(self.host, "_confirm_install_ready", None)
        begin = getattr(self.host, "_begin_install_exit", None)
        if not callable(confirm) or not callable(begin):
            with self._lock:
                self._state = "failed"
                self._error = _t("主窗口缺少安装确认入口", "Host is missing the install confirmation entry")
                self._error_code = "no_confirm_entry"
            return
        with self._lock:
            if self._state not in ("ready", "prompt_pending", "later"):
                return
            self._state = "installing"
            self._prompt_shown = False
            self._prompt_dismissed = True
            self._details_open = False
            self._render_locked()
        choice = "later"
        try:
            choice = str(confirm(None, fresh, manual=False) or "later")
        except Exception as exc:
            with self._lock:
                self._last_error = type(exc).__name__ + ": " + str(exc)
            choice = "later"
        if choice == "install":
            ok = False
            try:
                ok = bool(begin(fresh))
            except Exception as exc:
                with self._lock:
                    self._last_error = type(exc).__name__ + ": " + str(exc)
                ok = False
            with self._lock:
                if ok:
                    self._plan = fresh
                    self._path = str(fresh.get("installer_path") or self._path or "")
                    self._invalidate_plan_policy("background_install_started")
                    self._state = "installing"
                    self._prompt_shown = False
                    self._details_open = False
                else:
                    self._plan = fresh
                    self._path = str(fresh.get("installer_path") or self._path or "")
                    self._ticket = None
                    self._state = "later"
                    self._prompt_shown = False
                    self._prompt_dismissed = True
                    # ZH: 交接被保护/不确定时主窗口保留本地化 blocked 说明；在状态栏详情中展示，不拼英文异常，也不丢已下载计划。 EN: On protected/uncertain handoff the host keeps a localised blocked notice; show it in status/details without raw English or discarding the verified plan.
                    self._details_open = bool(str(getattr(self.host, "_update_handoff_state", "") or "") == "blocked" or getattr(self, "_handoff_notice", None) is not None)
                    if ident:
                        prompted = getattr(self.host, "_update_prompted_identities", None)
                        if isinstance(prompted, set):
                            prompted.add(ident)
                self._render_locked()
            return
        with self._lock:
            self._plan = fresh
            self._path = str(fresh.get("installer_path") or self._path or "")
            self._ready_context = self._current_context()
            self._mark_later_locked()
            self._render_locked()

    def _verify_plan_fresh(self, plan: dict) -> dict:
        fn = getattr(self.host, "_verify_update_plan", None)
        if callable(fn):
            return fn(plan)
        from .. import update_handoff as UH
        return UH.verify_install_plan(self._svc(), plan)

    def _show_install_error(self, message: str) -> None:
        fn = getattr(self.host, "_show_install_error", None)
        if callable(fn):
            try:
                fn(str(message or ""))
            except Exception:
                pass

    # ---- rendering --------------------------------------------------------

    def _labels_locked(self) -> dict:
        return {
            "details": _t("详情", "Details"),
            "details_collapse": _t("收起", "Collapse"),
            "close_details": _t("关闭详情", "Close details"),
            "install": _t("安装", "Install"),
            "later": _t("稍后", "Later"),
            "open": _t("打开位置", "Open location"),
            "open_window": _t("打开更新窗口", "Open update window"),
            "cancel": _tr_or("ui.update.cancel", "取消下载", "Cancel download"),
            "retry": _tr_or("ui.update.retry", "重试下载", "Retry download"),
            "dismiss": _t("关闭", "Dismiss"),
            "checking": _t("检查更新…", "Checking for updates…"),
            "cancelled": _t("已取消下载", "Download cancelled"),
            "installing": _t("正在交接安装", "Handing off to installer"),
            "blocked": _tr_or("ui.update.handoff.blocked_chip", "更新交接受阻", "Update handoff blocked"),
            "close_keeps": _t("关闭详情不会取消后台任务。", "Closing details does not cancel the background task."),
        }

    def _phase_label_locked(self, phase: str) -> str:
        return _phase_text(phase)

    def _detail_lines_locked(self, dl: dict) -> str:
        version = str(dl.get("version") or "")
        received = int(dl.get("received", 0) or 0)
        total = int(dl.get("total", 0) or 0)
        pct = int(round(received * 100.0 / total)) if total > 0 else 0
        rate = float(dl.get("rate_bps", 0.0) or 0.0)
        phase = str(dl.get("phase") or "")
        if total > 0:
            first = "%s %s / %s · %d%%" % (_t("已收", "Received"), format_bytes(received), format_bytes(total), pct)
        else:
            first = "%s %s / — · %s" % (_t("已收", "Received"), format_bytes(received), _t("总量未知", "total unknown"))
        lines = [first]
        rate_txt = format_rate(rate)
        if rate_txt:
            lines.append("%s %s" % (_t("速度", "Speed"), rate_txt))
        lines.append("%s %s" % (_t("阶段", "Phase"), self._phase_label_locked(phase) or phase or "—"))
        fname = str((dl.get("path") or ""))
        if fname:
            lines.append("%s %s" % (_t("文件", "File"), fname))
        else:
            lines.append("%s %s" % (_t("文件", "File"), _t("下载缓存目录", "download cache folder")))
        lines.append(str(self._labels_locked().get("close_keeps") or ""))
        return "\n".join([x for x in lines if x])

    def _status_dict(self, summary: str, detail: str, icon: str, tone: str, full: str, compact: str,
                     minimal: str, *, progress=None, indeterminate: bool = False, show_line: bool = False) -> dict:
        tooltip = (summary + ("\n" + detail if detail else "")).strip()
        return {
            "icon": icon, "tone": tone, "text_full": full, "text_compact": compact, "text_minimal": minimal,
            "accessible": summary or full, "summary": summary, "detail": detail, "tooltip": tooltip,
            "progress": progress, "indeterminate": bool(indeterminate),
            "show_line": bool(show_line and (progress is not None or indeterminate)),
        }

    def _plan_detail_locked(self, plan=None) -> str:
        plan = plan if isinstance(plan, dict) and plan else (self._plan or {})
        version = str(plan.get("version") or "")
        filename = str(plan.get("filename") or Path(str(plan.get("installer_path") or self._path or "")).name)
        info = self._last_download_info or {}
        lines = []
        if version:
            lines.append("%s %s" % (_t("目标版本", "Target version"), version))
        if info:
            rec = int(info.get("received", 0) or 0)
            total = int(info.get("total", 0) or 0)
            if total > 0:
                lines.append("%s %s / %s" % (_t("已下载", "Downloaded"), format_bytes(rec), format_bytes(total)))
            elif rec > 0:
                lines.append("%s %s" % (_t("已下载", "Downloaded"), format_bytes(rec)))
            rate_txt = format_rate(info.get("rate_bps", 0.0))
            if rate_txt:
                lines.append("%s %s" % (_t("速度", "Speed"), rate_txt))
        if filename:
            lines.append("%s %s" % (_t("文件", "File"), filename))
        lines.append(_t("已通过签名目录与文件校验。", "Verified against the signed catalog and file hash."))
        lines.append(str(self._labels_locked().get("close_keeps") or ""))
        return "\n".join([x for x in lines if x])

    def _host_handoff_locked(self):
        return (str(getattr(self.host, "_update_handoff_state", "") or ""),
                str(getattr(self.host, "_update_handoff_notice_text", "") or ""))

    def show_handoff_notice(self, state, notice, *, detail="", plan=None, slow=False):
        "ZH: 由主窗口驱动的非阻塞提示：把普通复用/等待/待确认状态放进既有状态栏任务项与详情层，不弹模态框、不抢焦点、不取消计划。 EN: Host-driven non-blocking notice: render ordinary reuse/waiting/pending-confirmation state in the existing status-bar task item and details, never as a modal, never stealing focus or discarding the plan."
        with self._lock:
            self._handoff_notice = {
                "state": str(state or "notice"), "notice": str(notice or ""), "detail": str(detail or ""),
                "plan": dict(plan) if isinstance(plan, dict) else None, "slow": bool(slow),
                "at": time.monotonic(),
            }
            self._details_open = True
            self._prompt_dismissed = False
            self._render_locked()
            return dict(self._handoff_notice)

    def clear_handoff_notice(self, *, render=True):
        "ZH: 清除主窗口驱动的非阻塞提示并恢复常驻入口；不影响下载/计划。 EN: Clear the host-driven non-blocking notice and restore the permanent entry; never affects download or plan."
        with self._lock:
            if self._handoff_notice is None:
                return
            self._handoff_notice = None
            self._details_open = False
            if render:
                self._render_locked()

    def refresh_handoff_view(self):
        "ZH: 宿主更新交接状态后重新渲染状态栏任务项（blocked 等既有提示保持可见，不改变任务）。 EN: Re-render the status-bar task item after host handoff state changes (keeps existing blocked notices visible; never changes the task)."
        with self._lock:
            self._render_locked()

    def _handoff_notice_active_locked(self) -> bool:
        return bool(self._handoff_notice is not None and self._state not in ("downloading", "verifying", "closed", "invalidated"))

    def _build_handoff_notice_locked(self) -> Optional[dict]:
        hn = self._handoff_notice or {}
        state = str(hn.get("state") or "")
        notice = str(hn.get("notice") or "")
        detail = str(hn.get("detail") or "")
        plan = hn.get("plan") if isinstance(hn.get("plan"), dict) else (self._plan if isinstance(self._plan, dict) else {})
        version = str(plan.get("version") or self._last_version or "")
        labels = dict(self._labels_locked())
        plan_lines = self._plan_detail_locked(plan) if plan else ""
        flags = {"show_cancel": False, "cancel_enabled": False, "show_retry": False, "retry_enabled": False,
                 "show_later": False, "show_open": False, "show_install": False, "show_dismiss": False,
                 "show_open_window": True, "details_visible": bool(self._details_visible_locked()),
                 "prompt_visible": False, "visible": True}
        def make(summary, detail_text, icon, tone, full, compact, minimal, **kw):
            data = dict(flags)
            data.update(kw)
            data.update({"state": "handoff_notice", "summary": summary, "detail": detail_text,
                         "labels": labels,
                         "status": self._status_dict(summary, detail_text, icon, tone, full, compact, minimal),
                         "progress": None, "version": version})
            return data
        text = detail + ("\n" + plan_lines if plan_lines else "")
        details_visible = bool(self._details_visible_locked())
        if state == "reused":
            labels["dismiss"] = labels.get("dismiss") or _t("关闭", "Dismiss")
            chip = _tr_or("ui.update.handoff.reused_chip", "复用中", "Reused")
            return make(notice, text, "↻", "accent", "↻ %s %s" % (version, chip), "↻ " + chip, "↻",
                        show_open_window=True, show_dismiss=True, details_visible=details_visible, visible=True)
        if state == "preparing":
            labels["retry"] = _tr_or("ui.update.handoff.retry", "重试", "Retry")
            labels["dismiss"] = labels.get("dismiss") or _t("关闭", "Dismiss")
            chip = _tr_or("ui.update.handoff.preparing_chip", "准备中", "Preparing")
            return make(notice, text, "…", "accent", "… %s %s" % (version, chip), "… " + chip, "…",
                        show_open_window=True, show_retry=True, retry_enabled=True, show_dismiss=True,
                        details_visible=details_visible, visible=True)
        if state in ("confirming", "confirming_slow"):
            labels["cancel"] = _tr_or("ui.update.handoff.cancel_wait", "取消等待", "Cancel waiting")
            labels["retry"] = _tr_or("ui.update.handoff.recheck_now", "重新检测", "Re-check")
            chip = _tr_or("ui.update.handoff.confirming_chip", "等待确认", "Confirming")
            return make(notice, text, "↗", "accent", "↗ %s %s" % (version, chip), "↗ " + chip, "↗",
                        show_cancel=True, cancel_enabled=True, show_retry=True, retry_enabled=True,
                        show_open_window=False, details_visible=details_visible, visible=True)
        if state in ("withdrawing", "withdrawing_slow"):
            labels["retry"] = _tr_or("ui.update.handoff.retry_withdraw", "重试撤回", "Retry withdrawal")
            chip = _tr_or("ui.update.handoff.withdrawing_slow_chip" if state == "withdrawing_slow" else "ui.update.handoff.withdrawing_chip",
                          "撤回待确认" if state == "withdrawing_slow" else "撤回中",
                          "Withdrawal unconfirmed" if state == "withdrawing_slow" else "Withdrawing")
            return make(notice, text, "…", "accent", "… %s %s" % (version, chip), "… " + chip, "…",
                        show_retry=True, retry_enabled=True, show_open_window=False,
                        details_visible=details_visible, visible=True)
        if state in ("cancelled_notice", "cancelled"):
            labels["retry"] = _tr_or("ui.update.handoff.retry", "重试", "Retry")
            labels["dismiss"] = labels.get("dismiss") or _t("关闭", "Dismiss")
            chip = _tr_or("ui.update.handoff.cancelled_chip", "已取消等待", "Waiting cancelled")
            return make(notice, text, "×", "weak", "× %s %s" % (version, chip), "× " + chip, "×",
                        show_retry=True, retry_enabled=True, show_dismiss=True, show_open_window=True,
                        details_visible=details_visible, visible=True)
        return make(notice or _t("更新提示", "Update notice"), text, "i", "accent", notice, notice, "i",
                    show_open_window=True, show_dismiss=True, details_visible=details_visible, visible=True)

    def _build_view_locked(self) -> Optional[dict]:
        labels = self._labels_locked()
        st = self._state
        version = ""
        detail = ""
        flags = {"show_cancel": False, "cancel_enabled": False, "show_retry": False, "retry_enabled": False,
                 "show_later": False, "show_open": False, "show_install": False, "show_dismiss": False,
                 "show_open_window": True, "details_visible": False, "prompt_visible": False, "visible": True}
        visible = self._details_visible_locked()
        flags["details_visible"] = visible
        flags["prompt_visible"] = self._prompt_visible_locked()
        if self._handoff_notice_active_locked():
            return self._build_handoff_notice_locked()

        def make(summary, detail_text, icon, tone, full, compact, minimal, **kw):
            data = dict(flags)
            data.update(kw)
            data.update({"state": st if st not in ("waiting_check",) else "checking", "summary": summary,
                         "detail": detail_text, "labels": labels,
                         "status": self._status_dict(summary, detail_text, icon, tone, full, compact, minimal,
                                                     progress=data.pop("progress", None),
                                                     indeterminate=data.pop("indeterminate", False),
                                                     show_line=data.pop("show_line", False)),
                         "progress": None, "version": version})
            return data

        # Checking is a distinct status even before a download task exists (the startup check arms the coordinator).
        if st in ("idle", "waiting_check") and self._armed and not self._check_consumed:
            summary = _t("正在检查更新…", "Checking for updates…")
            detail = _t("正在读取签名目录并核对当前版本；尚未开始下载。", "Reading the signed catalog and checking the current version; no download has started.")
            return make(summary, detail, "⟳", "accent", "⟳ " + _t("检查中…", "Checking…"),
                        "⟳ " + _t("检查中", "Checking"), "⟳", progress=None, indeterminate=True, show_line=True,
                        show_open_window=False, visible=True)

        if st in ("downloading", "verifying"):
            dl = self._download or {}
            version = str(dl.get("version") or "")
            phase = str(dl.get("phase") or "")
            received = int(dl.get("received", 0) or 0)
            total = int(dl.get("total", 0) or 0)
            pct = int(round(received * 100.0 / total)) if total > 0 else 0
            pct = max(0, min(100, pct))
            verifying = st == "verifying" or phase in ("verifying", "cached", "verified")
            cancelling = bool(dl.get("cancel_requested"))
            detail = self._detail_lines_locked(dl)
            if cancelling:
                summary = _t("正在取消后台下载…", "Cancelling background download…")
                icon, tone = "×", "warn"
                full = "× %s %s" % (version, _t("取消中", "Cancelling"))
                compact, minimal = "× " + _t("取消中", "Cancelling"), "×"
                return make(summary, detail, icon, tone, full, compact, minimal, progress=(pct if total > 0 else None),
                            indeterminate=(total <= 0), show_line=True, show_cancel=True, cancel_enabled=False,
                            show_open_window=True, visible=True)
            if verifying:
                if phase == "cached":
                    summary = _t("已缓存，正在复核更新 %s…" % version, "Cached; re-verifying update %s…" % version)
                else:
                    summary = _t("正在校验更新 %s…" % version, "Verifying update %s…" % version)
                full = "⟳ %s %s" % (version, _t("校验中", "Verifying"))
                compact, minimal = "⟳ " + _t("校验中", "Verifying"), "⟳"
                # Never call this “verified/ready” until build_install_plan succeeds and state becomes ready.
                return make(summary, detail, "⟳", "accent", full, compact, minimal, progress=None,
                            indeterminate=True, show_line=True, show_cancel=True, cancel_enabled=True,
                            show_open_window=True, visible=True)
            if total > 0:
                summary = _t("正在后台下载更新 %s · %d%%" % (version, pct), "Downloading update %s in background · %d%%" % (version, pct))
                full = "↓ %s %d%%" % (version, pct)
                compact, minimal = "↓ %d%%" % pct, "↓"
                return make(summary, detail, "↓", "accent", full, compact, minimal, progress=pct,
                            indeterminate=False, show_line=True, show_cancel=True, cancel_enabled=True,
                            show_open_window=True, visible=True)
            summary = _t("正在后台下载更新 %s · 已收 %s" % (version, format_bytes(received)),
                         "Downloading update %s in background · %s received" % (version, format_bytes(received)))
            full = "↓ %s %s" % (version, format_bytes(received))
            compact, minimal = "↓ " + format_bytes(received), "↓"
            return make(summary, detail, "↓", "accent", full, compact, minimal, progress=None,
                        indeterminate=True, show_line=True, show_cancel=True, cancel_enabled=True,
                        show_open_window=True, visible=True)

        if st == "deferred":
            version = str((self._pending_target or {}).get("version") or "")
            if self._deferred_reason == "deferred_recording":
                summary = _t("已暂停自动下载：正在录制，录制结束后继续", "Auto-download paused while recording; it resumes after recording stops")
            else:
                summary = _t("已暂停自动下载：高负载采集，空闲后继续", "Auto-download paused during high-load acquisition; it resumes when idle")
            detail = _t("不会停止采集或录制；恢复空闲后自动继续下载。", "Capture and recording are never stopped; the download resumes automatically when idle.")
            return make(summary, detail, "⏸", "warn", "⏸ %s %s" % (version, _t("已暂停", "Paused")),
                        "⏸ " + _t("已暂停", "Paused"), "⏸", show_cancel=True, cancel_enabled=True, visible=True)

        if st in ("ready", "prompt_pending", "later"):
            plan = self._plan or {}
            version = str(plan.get("version") or self._last_version or "")
            summary = _t("更新已下载：%s" % version, "Update downloaded: %s" % version)
            detail = self._plan_detail_locked()
            hs, notice = self._host_handoff_locked()
            blocked = bool(hs == "blocked" and notice)
            if blocked:
                summary = notice
                detail = notice + "\n" + detail
                return make(summary, detail, "!", "warn", "! %s %s" % (version, _t("交接受阻", "Blocked")),
                            "! " + _t("交接受阻", "Blocked"), "!", show_install=True, show_later=True,
                            show_open=True, show_open_window=True, details_visible=True, visible=True)
            return make(summary, detail, "↑", "ok", "↑ %s %s" % (version, _t("可安装", "Ready")),
                        "↑ " + _t("可安装", "Ready"), "↑", show_install=True, show_later=True, show_open=True,
                        show_open_window=True, details_visible=visible, prompt_visible=bool(self._prompt_visible_locked()),
                        visible=True)

        if st == "failed":
            version = str(self._plan.get("version") if isinstance(self._plan, dict) else self._last_version or "")
            hs, notice = self._host_handoff_locked()
            blocked = bool(hs == "blocked" and notice)
            if blocked:
                summary = notice
                detail = notice + "\n" + self._plan_detail_locked()
                return make(summary, detail, "!", "warn", "! %s %s" % (version, _t("交接受阻", "Blocked")),
                            "! " + _t("交接受阻", "Blocked"), "!", show_install=True, show_later=False,
                            show_dismiss=True, show_open_window=True, details_visible=True, visible=True)
            err = self._error or _t("未知错误", "unknown error")
            summary = _t("后台更新失败：%s" % err, "Background update failed: %s" % err)
            detail = "%s: %s\n%s" % (_t("错误代码", "Error code"), self._error_code or "—", err)
            return make(summary, detail, "!", "error", "! %s %s" % (version, _t("失败", "Failed")),
                        "! " + _t("失败", "Failed"), "!", show_retry=True, retry_enabled=True,
                        show_dismiss=True, show_open_window=True, visible=True)

        if st == "cancelled":
            version = str(self._last_version or "")
            summary = _t("已取消后台下载", "Background download cancelled")
            detail = _t("取消只停止本次后台下载并清理本次新建的半成品；不会自动重试。可点击重试或关闭。",
                        "Cancel stops this background download and removes partials created by it; it never retries automatically. You can Retry or Dismiss.")
            detail = detail + "\n" + str(labels.get("close_keeps") or "")
            return make(summary, detail, "×", "weak", "× %s %s" % (version, _t("已取消", "Cancelled")),
                        "× " + _t("已取消", "Cancelled"), "×", show_retry=True, retry_enabled=True,
                        show_dismiss=True, show_open_window=True, visible=True)

        if st == "installing":
            version = str((self._plan or {}).get("version") or self._last_version or "")
            hs, notice = self._host_handoff_locked()
            if hs == "blocked" and notice:
                summary = notice
                detail = notice + "\n" + self._plan_detail_locked()
                return make(summary, detail, "!", "warn", "! %s %s" % (version, _t("交接受阻", "Blocked")),
                            "! " + _t("交接受阻", "Blocked"), "!", show_open_window=True,
                            details_visible=True, visible=True)
            pending_txt = str(labels.get("installing") or "")
            if hs in ("pending", "handoff"):
                summary = _t("正在交接安装：%s" % version, "Handing off to install: %s" % version)
                detail = notice or _tr_or("ui.update.exit.pending", "正在停止并保存，请稍候…", "Stopping and saving; please wait…")
                if hs == "pending":
                    full = "↗ %s %s" % (version, _t("等待确认", "Waiting"))
                    compact = "↗ " + _t("等待", "Waiting")
                else:
                    full = "↗ %s %s" % (version, _t("正在交接", "Handing off"))
                    compact = "↗ " + _t("交接中", "Handing off")
                return make(summary, detail, "↗", "accent", full, compact, "↗",
                            show_open_window=True, details_visible=visible, visible=True)
            summary = _t("正在交接安装…", "Handing off to the installer…")
            detail = _tr_or("ui.update.exit.pending", "正在停止并保存，请稍候…", "Stopping and saving; please wait…")
            return make(summary, detail, "↗", "accent", "↗ " + _t("正在交接", "Handing off"),
                        "↗ " + _t("交接中", "Handing off"), "↗", show_open_window=True,
                        details_visible=visible, visible=True)

        return None

    def _render_locked(self) -> None:
        self._update_strip_locked()

    def _update_strip_locked(self) -> None:
        st = self._state
        if self._shutdown or st in ("closed", "invalidated"):
            try:
                self._strip.hide()
            except Exception:
                pass
            self._last_view = None
            return
        if st == "later" and self._handoff_notice is None:
            hs, _notice = self._host_handoff_locked()
            if hs != "blocked":
                try:
                    self._strip.hide()
                except Exception:
                    pass
                self._last_view = None
                return
        view = self._build_view_locked()
        if view is None:
            try:
                self._strip.hide()
            except Exception:
                pass
            self._last_view = None
            return
        try:
            self._strip.render(view)
            self._last_view = dict(view)
            if view.get("visible", True):
                if not self._strip.isVisible():
                    self._strip.show()
                self._strip.place()
            else:
                self._strip.hide()
        except Exception as exc:
            self._last_error = type(exc).__name__ + ": " + str(exc)

    def eventFilter(self, obj, event):
        "ZH: 宿主窗口尺寸变化时重新贴靠底栏；只处理显示/尺寸事件。 EN: Re-anchor the strip when the host resizes; only show/resize events are handled."
        try:
            if obj is self.host and event.type() in (QEvent.Resize, QEvent.Show, QEvent.Move):
                if self._strip.isVisible():
                    QTimer.singleShot(0, self._strip.place)
        except Exception:
            pass
        return super().eventFilter(obj, event)
