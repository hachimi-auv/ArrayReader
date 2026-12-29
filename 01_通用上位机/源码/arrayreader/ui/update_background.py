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

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget,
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


class UpdateActivityStrip(QFrame):
    """ZH: 非中断底栏：后台下载进度/取消/展开详情，完成后显示“更新已下载：安装/稍后/打开位置”。
    EN: Non-interrupting bottom strip: background progress/cancel/expandable details, then the “Update downloaded: Install/Later/Open location” prompt.

 该控件始终作为主窗口的子控件显示（非独立窗口、非模态），显示时不激活窗口也不抢占键盘焦点。"""
    install_clicked = Signal()
    later_clicked = Signal()
    open_folder_clicked = Signal()
    cancel_clicked = Signal()
    retry_clicked = Signal()
    dismiss_clicked = Signal()
    details_clicked = Signal()

    def __init__(self, host: QWidget):
        super().__init__(host)
        self._host = host
        self._view: dict = {}
        self.setObjectName("updateActivityStrip")
        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Raised)
        self.setAutoFillBackground(True)
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        try:
            self.setPalette(host.palette())
        except Exception:
            pass
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 9, 12, 9)
        outer.setSpacing(6)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.lbl_summary = QLabel("")
        self.lbl_summary.setObjectName("updateActivitySummary")
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_summary.setFocusPolicy(Qt.NoFocus)
        top.addWidget(self.lbl_summary, 1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setMinimumWidth(96)
        self.progress_bar.setMaximumWidth(150)
        self.progress_bar.setFocusPolicy(Qt.NoFocus)
        self.progress_bar.setVisible(False)
        top.addWidget(self.progress_bar, 0, Qt.AlignVCenter)
        self.btn_details = self._make_button("details", self.details_clicked)
        top.addWidget(self.btn_details)
        outer.addLayout(top)
        self.details_panel = QWidget(self)
        self.details_panel.setObjectName("updateActivityDetails")
        dl = QVBoxLayout(self.details_panel)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(2)
        self.lbl_detail = QLabel("")
        self.lbl_detail.setObjectName("updateActivityDetailText")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_detail.setFocusPolicy(Qt.NoFocus)
        dl.addWidget(self.lbl_detail)
        self.details_panel.setVisible(False)
        outer.addWidget(self.details_panel)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        actions.addStretch(1)
        self.btn_open_folder = self._make_button("open_folder", self.open_folder_clicked)
        self.btn_later = self._make_button("later", self.later_clicked)
        self.btn_install = self._make_button("install", self.install_clicked, primary=True)
        self.btn_cancel = self._make_button("cancel", self.cancel_clicked)
        self.btn_retry = self._make_button("retry", self.retry_clicked)
        self.btn_dismiss = self._make_button("dismiss", self.dismiss_clicked)
        for btn in (self.btn_open_folder, self.btn_later, self.btn_install,
                    self.btn_cancel, self.btn_retry, self.btn_dismiss):
            actions.addWidget(btn)
            btn.setVisible(False)
        outer.addLayout(actions)
        self.setFocusPolicy(Qt.NoFocus)
        self.hide()

    def _make_button(self, name: str, signal, *, primary: bool = False) -> QPushButton:
        "ZH: 创建不抢焦点/非默认按钮并连接信号。 EN: Create a non-focused, non-default button wired to a signal."
        btn = QPushButton("")
        btn.setObjectName("primary" if primary else ("updateActivityBtn_" + name))
        btn.setAutoDefault(False)
        btn.setDefault(False)
        btn.setFocusPolicy(Qt.TabFocus)
        btn.setVisible(False)
        btn.clicked.connect(lambda: signal.emit())
        return btn

    def is_non_modal(self) -> bool:
        "ZH: 语义检查：本提示条不是模态窗口。 EN: Semantic check: this strip is never a modal window."
        return bool(self.windowModality() == Qt.NonModal and not self.isWindow())

    def render(self, view: dict) -> None:
        "ZH: 用协调器提供的快照渲染文本、进度与按钮；不主动显示/激活/抢焦点。 EN: Render text, progress and buttons from the coordinator snapshot; never shows/activates/steals focus itself."
        self._view = dict(view or {})
        labels = self._view.get("labels") or {}
        self.lbl_summary.setText(str(self._view.get("summary") or ""))
        self.lbl_summary.setAccessibleName(str(self._view.get("summary") or ""))
        self.lbl_detail.setText(str(self._view.get("detail") or ""))
        progress = self._view.get("progress")
        if progress is None:
            self.progress_bar.setVisible(False)
        else:
            try:
                pct = max(0, min(100, int(progress)))
            except Exception:
                pct = 0
            self.progress_bar.setValue(int(pct * 10))
            self.progress_bar.setVisible(True)
            self.progress_bar.setAccessibleName(str(self._view.get("summary") or ""))
            self.progress_bar.setAccessibleDescription(str(self._view.get("detail") or ""))
        show_details = bool(self._view.get("show_details"))
        details_open = bool(self._view.get("details_open"))
        self.btn_details.setVisible(show_details)
        self.btn_details.setText(str(labels.get("details_collapse" if details_open else "details") or _t("详情", "Details")))
        self.btn_details.setAccessibleName(self.btn_details.text())
        self.details_panel.setVisible(bool(show_details and details_open))
        mapping = (
            ("btn_install", "show_install", "install"),
            ("btn_later", "show_later", "later"),
            ("btn_open_folder", "show_open", "open"),
            ("btn_cancel", "show_cancel", "cancel"),
            ("btn_retry", "show_retry", "retry"),
            ("btn_dismiss", "show_dismiss", "dismiss"),
        )
        for attr, flag, label_key in mapping:
            btn = getattr(self, attr)
            visible = bool(self._view.get(flag))
            btn.setVisible(visible)
            if visible:
                text = str(labels.get(label_key) or "")
                if text:
                    btn.setText(text)
                    btn.setAccessibleName(text)
        self.btn_cancel.setEnabled(bool(self._view.get("cancel_enabled", True)))
        self.btn_retry.setEnabled(bool(self._view.get("retry_enabled", True)))
        self.adjustSize()
        self.place()

    def place(self) -> None:
        "ZH: 将提示条贴靠主窗口底部中央，保持在窗口内。 EN: Anchor the strip at the bottom centre of the host window, clamped inside it."
        host = self._host
        if host is None:
            return
        try:
            hw = max(1, int(host.width()))
            hh = max(1, int(host.height()))
            width = max(280, min(660, hw - 24))
            self.setFixedWidth(width)
            self.adjustSize()
            height = max(1, int(self.sizeHint().height()))
            x = max(8, (hw - width) // 2)
            y = max(8, hh - height - 16)
            self.move(x, y)
        except Exception:
            pass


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
        try:
            host.installEventFilter(self)
        except Exception:
            pass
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
            self._prompt_shown = False
            self._auto_pending = False
            self._policy_invalidate("background_shutdown")
            try:
                self._strip.hide()
            except Exception:
                pass
            try:
                self.host.removeEventFilter(self)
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
            "details_open": bool(self._details_open),
            "started_count": int(self._starts),
            "target_version": str((self._pending_target or {}).get("version") or plan.get("version") or ""),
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
            "strip_parent_is_host": bool(self._strip.parentWidget() is self.host),
            "strip_modal": bool(self._strip.windowModality() != Qt.NonModal),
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
        self._details_open = False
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
        self._state = "invalidated"

    def _handle_guard_locked(self, guard: str) -> None:
        if self._state == "installing":
            return
        self._guard = guard
        if self._download is not None and self._download.get("running"):
            self._invalidate_active_locked("guard_" + guard)
            return
        if self._state == "waiting_check":
            self._armed = False
            self._check_consumed = True
            self._state = "idle"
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
        self._auto_pending = False
        self._state = "later"

    # ---- UI actions -------------------------------------------------------
    def _on_details_clicked(self) -> None:
        with self._lock:
            self._details_open = not self._details_open
            self._render_locked()

    def _on_later_clicked(self) -> None:
        with self._lock:
            if self._state not in ("ready", "prompt_pending", "later"):
                return
            self._mark_later_locked()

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
            dl = self._download
            if dl is not None and dl.get("running"):
                dl["cancel_requested"] = True
                try:
                    dl["cancel"].set()
                except Exception:
                    pass
                return
            if self._state == "deferred":
                self._auto_pending = False
                self._cancelled_identity = self._pending_context
                self._pending_target = None
                self._pending_context = None
                self._invalidate_plan_policy("user_cancelled")
                self._state = "cancelled"
                return

    def _on_retry_clicked(self) -> None:
        with self._lock:
            if self._state not in ("failed", "cancelled"):
                return
            if self._guard_reason():
                return
            if not self._auto_allowed_now():
                self._state = "idle"
                return
            target = self._target_now()
            if target is None or not self._is_installer_target(target):
                self._state = "idle"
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

    def _on_dismiss_clicked(self) -> None:
        with self._lock:
            if self._state in ("failed", "cancelled"):
                self._state = "idle"
                self._prompt_shown = False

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
            self._strip.hide()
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
                else:
                    self._plan = fresh
                    self._path = str(fresh.get("installer_path") or self._path or "")
                    self._ticket = None
                    self._state = "later"
                    self._prompt_shown = False
                    if ident:
                        prompted = getattr(self.host, "_update_prompted_identities", None)
                        if isinstance(prompted, set):
                            prompted.add(ident)
                self._strip.hide()
            return
        with self._lock:
            self._plan = fresh
            self._path = str(fresh.get("installer_path") or self._path or "")
            self._ready_context = self._current_context()
            self._mark_later_locked()
            self._strip.hide()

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
            "install": _t("安装", "Install"),
            "later": _t("稍后", "Later"),
            "open": _t("打开位置", "Open location"),
            "cancel": _tr_or("ui.update.cancel", "取消下载", "Cancel download"),
            "retry": _tr_or("ui.update.retry", "重试下载", "Retry download"),
            "dismiss": _t("关闭", "Dismiss"),
        }

    def _phase_label_locked(self, phase: str) -> str:
        return _phase_text(phase)

    def _detail_lines_locked(self, dl: dict) -> str:
        version = str(dl.get("version") or "")
        received = int(dl.get("received", 0) or 0)
        total = int(dl.get("total", 0) or 0)
        pct = int(dl.get("progress", 0) or 0)
        rate = float(dl.get("rate_bps", 0.0) or 0.0)
        phase = str(dl.get("phase") or "")
        lines = [
            "%s %s / %s · %d%%" % (_t("已收", "Received"), format_bytes(received), format_bytes(total) if total > 0 else "—", pct),
        ]
        rate_txt = format_rate(rate)
        if rate_txt:
            lines.append("%s %s" % (_t("速度", "Speed"), rate_txt))
        lines.append("%s %s" % (_t("阶段", "Phase"), self._phase_label_locked(phase) or phase or "—"))
        fname = str((dl.get("path") or ""))
        if fname:
            lines.append("%s %s" % (_t("文件", "File"), fname))
        else:
            lines.append("%s %s" % (_t("文件", "File"), _t("下载缓存目录", "download cache folder")))
        return "\n".join(lines)

    def _build_view_locked(self) -> Optional[dict]:
        labels = self._labels_locked()
        st = self._state
        if st in ("downloading", "verifying"):
            dl = self._download or {}
            version = str(dl.get("version") or "")
            phase = str(dl.get("phase") or "")
            received = int(dl.get("received", 0) or 0)
            total = int(dl.get("total", 0) or 0)
            pct = int(round(received * 100.0 / total)) if total > 0 else int(dl.get("progress", 0) or 0)
            pct = max(0, min(100, pct))
            verifying = st == "verifying" or phase in ("verifying", "cached", "verified")
            cancelling = bool(dl.get("cancel_requested"))
            if cancelling:
                summary = _t("正在取消后台下载…", "Cancelling background download…")
            elif verifying:
                if phase == "cached":
                    summary = _t("已缓存，正在复核更新 %s…" % version, "Cached; re-verifying update %s…" % version)
                else:
                    summary = _t("正在校验更新 %s…" % version, "Verifying update %s…" % version)
            else:
                summary = _t("正在后台下载更新 %s · %d%%" % (version, pct), "Downloading update %s in background · %d%%" % (version, pct))
            return {
                "state": st, "summary": summary, "detail": self._detail_lines_locked(dl),
                "progress": pct, "details_open": bool(self._details_open), "show_details": True,
                "show_cancel": True, "cancel_enabled": not cancelling, "show_retry": False,
                "show_later": False, "show_open": False, "show_install": False, "show_dismiss": False,
                "labels": labels,
            }
        if st == "deferred":
            if self._deferred_reason == "deferred_recording":
                summary = _t("已暂停自动下载：正在录制，录制结束后继续", "Auto-download paused while recording; it resumes after recording stops")
            else:
                summary = _t("已暂停自动下载：高负载采集，空闲后继续", "Auto-download paused during high-load acquisition; it resumes when idle")
            detail = _t("不会停止采集或录制；恢复空闲后自动继续下载。", "Capture and recording are never stopped; the download resumes automatically when idle.")
            return {
                "state": st, "summary": summary, "detail": detail, "progress": None,
                "details_open": bool(self._details_open), "show_details": True,
                "show_cancel": True, "cancel_enabled": True, "show_retry": False,
                "show_later": False, "show_open": False, "show_install": False, "show_dismiss": False,
                "labels": labels,
            }
        if st == "ready":
            plan = self._plan or {}
            version = str(plan.get("version") or "")
            filename = str(plan.get("filename") or Path(str(plan.get("installer_path") or self._path or "")).name)
            summary = _t("更新已下载：%s" % version, "Update downloaded: %s" % version)
            detail = _t("已通过签名目录与文件校验：%s" % filename, "Verified against the signed catalog and file hash: %s" % filename)
            return {
                "state": st, "summary": summary, "detail": detail, "progress": None,
                "details_open": bool(self._details_open), "show_details": False,
                "show_cancel": False, "cancel_enabled": False, "show_retry": False,
                "show_later": True, "show_open": True, "show_install": True, "show_dismiss": False,
                "labels": labels,
            }
        if st == "failed":
            err = self._error or _t("未知错误", "unknown error")
            summary = _t("后台更新失败：%s" % err, "Background update failed: %s" % err)
            detail = "%s: %s\n%s" % (_t("错误代码", "Error code"), self._error_code or "—", err)
            return {
                "state": st, "summary": summary, "detail": detail, "progress": None,
                "details_open": bool(self._details_open), "show_details": True,
                "show_cancel": False, "cancel_enabled": False, "show_retry": True, "retry_enabled": True,
                "show_later": False, "show_open": False, "show_install": False, "show_dismiss": True,
                "labels": labels,
            }
        return None

    def _render_locked(self) -> None:
        self._update_strip_locked()

    def _update_strip_locked(self) -> None:
        st = self._state
        if self._shutdown or st in ("idle", "invalidated", "installing", "closed", "waiting_check", "later", "cancelled", "prompt_pending"):
            try:
                self._strip.hide()
            except Exception:
                pass
            return
        view = self._build_view_locked()
        if view is None:
            try:
                self._strip.hide()
            except Exception:
                pass
            return
        try:
            self._strip.render(view)
            if not self._strip.isVisible():
                self._strip.show()
            try:
                self._strip.raise_()
            except Exception:
                pass
            self._strip.place()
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
