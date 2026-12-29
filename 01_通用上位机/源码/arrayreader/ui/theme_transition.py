"""ZH: 固定揭色主题切换动效：真实目标主题只应用一次，旧外观快照由临时覆盖层从左到右裁掉。

EN: Fixed reveal theme transition: the real target theme is applied once and the old appearance snapshot is clipped away left-to-right by a temporary overlay.

ZH: 用户变更：不提供动效选择器或重播入口，固定使用本模块的向右揭色；高对比切入/切出、系统减少动态、
首次启动和恢复配置一律即时切换。只快照本窗口的静态区域（不截桌面/其他窗口、不落盘），实时热图、曲线、
告警、停止区与底部时间轴不被旧画面覆盖；无法安全快照或内存超限时降级即时。

EN: User change: no motion selector or replay entry; this module always uses the reveal. High-contrast enter/leave,
system reduced motion, first launch and restored configuration switch instantly. Only static regions of this window
are captured (never the desktop or other windows, never written to disk); live heatmap, curves, alarms, stop area and
bottom timeline are never covered by old pixels. Unsafe capture or over-budget memory degrades to instant.
"""
from __future__ import annotations

import os
import sys
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

REVEAL_DURATION_MS = 340
REVEAL_BEZIER = (0.35, 0.0, 0.2, 1.0)
REVEAL_MAX_BYTES = 48 * 1024 * 1024


def cubic_bezier_progress(t, x1: float = REVEAL_BEZIER[0], y1: float = REVEAL_BEZIER[1],
                          x2: float = REVEAL_BEZIER[2], y2: float = REVEAL_BEZIER[3]) -> float:
    """ZH: 精确求 cubic-bezier(x1,y1,x2,y2) 在给定时间比例 t 的进度；用于 340ms 揭色曲线 (0.35,0,0.2,1)。 EN: Evaluate cubic-bezier(x1,y1,x2,y2) at time fraction t; used for the 340ms reveal curve (0.35,0,0.2,1)."""
    t = max(0.0, min(1.0, float(t)))
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0

    def _x(u):
        v = 1.0 - u
        return 3.0 * v * v * u * x1 + 3.0 * v * u * u * x2 + u * u * u

    def _y(u):
        v = 1.0 - u
        return 3.0 * v * v * u * y1 + 3.0 * v * u * u * y2 + u * u * u

    lo, hi = 0.0, 1.0
    for _ in range(48):
        mid = (lo + hi) * 0.5
        if _x(mid) < t:
            lo = mid
        else:
            hi = mid
    return _y((lo + hi) * 0.5)


def ease_reveal(t) -> float:
    """ZH: 揭色进度缓动（等价 cubic-bezier(0.35,0,0.2,1)）。 EN: Reveal easing (equivalent to cubic-bezier(0.35,0,0.2,1))."""
    return cubic_bezier_progress(t)


def reduced_motion_enabled() -> bool:
    """ZH: 读取系统减少动态效果偏好：ARRAYREADER_REDUCE_MOTION 环境变量优先，其次 Windows 动画设置；其他平台先返回 False。 EN: Read system reduced-motion preference: ARRAYREADER_REDUCE_MOTION overrides, then Windows animation setting; other platforms default False."""
    raw = str(os.environ.get("ARRAYREADER_REDUCE_MOTION", "")).strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            enabled = wintypes.BOOL()
            # ZH: SPI_GETCLIENTAREAANIMATION = 0x1042；返回 False 表示系统关闭了窗口动画。
            # EN: SPI_GETCLIENTAREAANIMATION = 0x1042; a false result means system window animations are off.
            ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
            if ok:
                return not bool(enabled.value)
        except Exception:
            pass
    return False


def default_static_regions(host) -> list:
    """ZH: 默认安全静态区域：活动栏、侧栏、页签条；绝不包括热图/曲线/告警/停止区/底部时间轴。 EN: Default safe static regions: activity rail, sidebar and tab strip; never heatmap/curves/alarms/stop area/bottom timeline."""
    out = []
    if host is None:
        return out
    candidates = []
    for attr in ("rail", "side"):
        candidates.append(getattr(host, attr, None))
    workspace = getattr(host, "workspace", None)
    candidates.append(getattr(workspace, "strip", None))
    for widget in candidates:
        try:
            if isinstance(widget, QWidget) and widget.isVisible() and widget.width() > 0 and widget.height() > 0 and widget not in out:
                out.append(widget)
        except Exception:
            pass
    return out


def default_live_activity(host) -> bool:
    """ZH: 判断主机是否处于采集/录制/回放等实时活动；实时时只过渡静态区域。 EN: Whether the host is acquiring/recording/replaying; live activity restricts the transition to static regions."""
    if host is None:
        return False
    try:
        if bool(getattr(host, "replay_playing", False)):
            return True
        if getattr(host, "recording", None) is not None:
            return True
        engine = getattr(host, "engine", None)
        boards = getattr(engine, "boards", None) or {}
        for board in boards.values():
            state = str(getattr(board, "state", "") or "")
            if state in ("capturing", "recording", "acquiring"):
                return True
            if bool(getattr(board, "recording", False)):
                return True
    except Exception:
        pass
    return False


class ThemeRevealOverlay(QWidget):
    """ZH: 临时揭色覆盖层：作为主窗口子控件覆盖相同区域，只绘制旧外观快照的右侧未揭部分；不抢焦点/鼠标/键盘，不每帧改 QSS。

    EN: Temporary reveal overlay: a child of the host covering the same rect that paints only the unrevealed right side of the old snapshot; never takes focus/mouse/keyboard and never resets QSS per frame."""

    def __init__(self, host):
        super().__init__(host)
        self.setObjectName("themeRevealOverlay")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("background:transparent;border:0;")
        self._layers = []
        self._progress = 0.0
        self._reverse = False
        self.hide()

    def layers(self) -> list:
        """ZH: 当前层列表（快照与主窗口坐标矩形）。 EN: Current layers (snapshot pixmaps and host-coordinate rects)."""
        return list(self._layers)

    def set_layers(self, layers) -> None:
        """ZH: 设置旧外观快照层。 EN: Set old-appearance snapshot layers."""
        self._layers = list(layers or [])
        self.update()

    def progress(self) -> float:
        """ZH: 当前揭色进度 0-1。 EN: Current reveal progress 0-1."""
        return float(self._progress)

    def set_progress(self, progress) -> None:
        """ZH: 设置进度并重绘；只更新裁切边界。 EN: Set progress and repaint; only the clip boundary changes."""
        self._progress = max(0.0, min(1.0, float(progress)))
        self.update()

    def cut_x(self) -> int:
        """ZH: 当前新主题可见的右边界（旧外观从该 x 起保留）。 EN: Current right edge of the new theme (old appearance stays from this x onward)."""
        return int(round(self.width() * self._progress))

    def begin(self, layers, *, reverse: bool = False, start_progress: float = 0.0) -> None:
        """ZH: 铺满宿主区域并显示；正向从 0 开始揭出目标，反向持候选快照从当前进度退回原主题。 EN: Cover the host; forward reveals the target from 0, reverse holds the candidate snapshot and retracts it toward the original from the current progress."""
        self._layers = list(layers or [])
        self._reverse = bool(reverse)
        self._progress = max(0.0, min(1.0, float(start_progress)))
        host = self.parentWidget()
        if host is not None:
            self.setGeometry(host.rect())
        self.show()
        try:
            self.raise_()
        except Exception:
            pass
        self.update()

    def clear(self) -> None:
        """ZH: 释放快照并隐藏。 EN: Drop snapshots and hide."""
        self._layers = []
        self.hide()

    def paintEvent(self, event):
        """ZH: 正向对每层画 x >= cut_x 的旧像素；反向画 x < cut_x 的候选像素，右侧露出宿主已恢复的原主题。 EN: Forward paints old pixels at x >= cut_x; reverse paints candidate pixels at x < cut_x so the restored original shows on the right."""
        if not self._layers:
            return
        painter = QPainter(self)
        cut = self.cut_x()
        if self._reverse:
            if cut > 0:
                for layer in self._layers:
                    rect = QRect(layer.get("rect") or QRect())
                    pix = layer.get("pixmap")
                    if pix is None or pix.isNull() or rect.isEmpty():
                        continue
                    if rect.left() >= cut:
                        continue
                    clip = QRect(rect)
                    clip.setRight(min(rect.right(), cut - 1))
                    if clip.isEmpty():
                        continue
                    painter.save()
                    painter.setClipRect(clip)
                    painter.drawPixmap(rect, pix, pix.rect())
                    painter.restore()
        elif cut < self.width():
            for layer in self._layers:
                rect = QRect(layer.get("rect") or QRect())
                pix = layer.get("pixmap")
                if pix is None or pix.isNull() or rect.isEmpty():
                    continue
                if rect.right() < cut:
                    continue
                clip = QRect(rect)
                clip.setLeft(max(rect.left(), cut))
                if clip.isEmpty():
                    continue
                painter.save()
                painter.setClipRect(clip)
                painter.drawPixmap(rect, pix, pix.rect())
                painter.restore()
        painter.end()


class ThemeRevealTransition(QObject):
    """ZH: 主题切换协调器：记录旧外观静态区域、真实应用目标主题一次、驱动固定向右揭色并在中断/缩放/切换语言/退出时收尾。

    EN: Theme transition coordinator: captures static old appearance, applies the real target theme once, drives the fixed left-to-right reveal and finishes on interruption/resize/language switch/exit."""

    progressChanged = Signal(float)
    revealFinished = Signal(dict)

    def __init__(self, host, apply_theme=None, *, duration_ms: int = REVEAL_DURATION_MS,
                 enabled: bool = True, max_bytes: int = REVEAL_MAX_BYTES,
                 static_regions_provider=None, live_activity_provider=None,
                 reduced_motion_provider=None, parent=None):
        super().__init__(parent if parent is not None else host)
        self._host = host
        self._apply_theme_explicit = apply_theme is not None
        self._apply_theme = apply_theme if apply_theme is not None else getattr(host, "_apply_theme", None)
        self._duration_ms = max(0, int(duration_ms))
        self._enabled = bool(enabled)
        self._max_bytes = max(0, int(max_bytes))
        self._static_regions_provider = static_regions_provider
        self._live_activity_provider = live_activity_provider or default_live_activity
        self._reduced_motion_provider = reduced_motion_provider or reduced_motion_enabled
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(self._duration_ms)
        self._anim.valueChanged.connect(self._on_value)
        self._anim.finished.connect(self._on_anim_finished)
        self._overlay = None
        self._layers = []
        self._applying = False
        self._animating = False
        self._progress = 0.0
        self._old_key = ""
        self._new_key = ""
        self._reason = ""
        self._started = 0.0
        self._last_summary = {}
        self._screen_sig = None
        self._reverse_mode = False
        self._reverse_from = 0.0
        self._preview_active = False
        self._session_origin_key = ""
        self._session_preview_key = ""
        self._pending_preview = None
        self._wire_host()

    def _call_apply(self, key: str, persist: bool = True):
        """ZH: 未显式注入 apply_theme 时动态取宿主当前方法，使测试/运行期替换的持久化包装同样生效。 EN: When apply_theme was not explicitly injected, resolve the host's current method so test/runtime replacement wrappers are honoured."""
        fn = self._apply_theme
        if not getattr(self, "_apply_theme_explicit", False) and self._host is not None:
            fn = getattr(self._host, "_apply_theme", fn)
        if fn is not None:
            fn(key, persist=persist)
        return fn

    def _wire_host(self) -> None:
        """ZH: 监听宿主事件与应用退出；连接跨屏信号（若窗口句柄已存在）。 EN: Watch host events and app quit; connect screen-change signals when a window handle exists."""
        try:
            if self._host is not None:
                self._host.installEventFilter(self)
        except Exception:
            pass
        try:
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self.finish)
        except Exception:
            pass
        self._wire_screen_signal()

    def _wire_screen_signal(self) -> None:
        """ZH: 连接当前窗口句柄的 screenChanged，跨屏时结束动画。 EN: Connect screenChanged of the current window handle so crossing screens finishes the animation."""
        try:
            handle = self._host.windowHandle() if self._host is not None else None
            if handle is None:
                return
            current = id(handle)
            if current == self._screen_sig:
                return
            handle.screenChanged.connect(lambda _screen=None: self.finish())
            self._screen_sig = current
        except Exception:
            pass

    def is_animating(self) -> bool:
        """ZH: 是否正在播放揭色。 EN: Whether a reveal is currently playing."""
        return bool(self._animating)

    def progress(self) -> float:
        """ZH: 当前缓动后进度 0-1。 EN: Current eased progress 0-1."""
        return float(self._progress)

    def duration_ms(self) -> int:
        """ZH: 当前配置的揭色时长。 EN: Configured reveal duration."""
        return int(self._duration_ms)

    def is_preview_active(self) -> bool:
        """ZH: 是否存在未确认的工作台试色会话。 EN: Whether an uncommitted workbench preview session exists."""
        return bool(self._preview_active)

    def preview_origin(self) -> str:
        """ZH: 试色会话打开选择器时的原始主题模式。 EN: Original theme mode captured when the preview session opened."""
        return str(self._session_origin_key or "")

    def preview_key(self) -> str:
        """ZH: 当前会话显示中的候选主题键。 EN: Candidate theme key currently displayed by the session."""
        return str(self._session_preview_key or "")

    def _set_preview_session(self, origin: str, key: str) -> None:
        self._preview_active = True
        self._session_origin_key = str(origin or "")
        self._session_preview_key = str(key or "")

    def _clear_preview_session(self) -> None:
        self._preview_active = False
        self._session_origin_key = ""
        self._session_preview_key = ""

    def last_summary(self) -> dict:
        """ZH: 最近一次切换摘要（原因、旧/新主题、是否动画、区域）。 EN: Last switch summary (reason, old/new theme, animated flag, regions)."""
        return dict(self._last_summary)

    def _looks_first_launch(self) -> bool:
        """ZH: 未保存过 theme 设置视为首次启动（即时）；无 settings 的宿主默认不是首次启动。 EN: Missing saved theme setting counts as first launch (instant); hosts without settings are not first launches."""
        try:
            settings = getattr(self._host, "settings", None)
            if settings is not None and hasattr(settings, "contains"):
                return not bool(settings.contains("theme"))
        except Exception:
            pass
        return False

    def _theme_data(self, key):
        """ZH: 解析主题数据（system 走 resolve）；失败返回空字典。 EN: Resolve theme data (system through resolve); empty dict on failure."""
        from .theme import resolve
        try:
            themes = getattr(self._host, "themes", None) or {}
            if not themes:
                return {}
            data = resolve(key, themes)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _kind_of(self, key) -> str:
        """ZH: 取主题 kind（含 system 解析）。 EN: Kind of a theme (including system resolution)."""
        try:
            from .theme import theme_kind
            return theme_kind(key, getattr(self._host, "themes", None) or {})
        except Exception:
            return str(self._theme_data(key).get("kind", ""))

    def _plan_regions(self):
        """ZH: 决定快照区域与内存预算：显式 provider 优先；实时活动时只取静态区域；否则整窗。 EN: Choose capture regions and memory budget: explicit provider first, static regions while live, whole host otherwise."""
        host = self._host
        live = False
        try:
            live = bool(self._live_activity_provider())
        except Exception:
            live = False
        if self._static_regions_provider is not None:
            try:
                raw = self._static_regions_provider() or []
            except Exception:
                raw = []
            regions = [w for w in raw if isinstance(w, QWidget) and w.isVisible() and w.width() > 0 and w.height() > 0]
            return {"regions": regions, "live": live, "mode": "static", "instant": "" if regions else "instant:no-static-regions"}
        if live:
            regions = default_static_regions(host)
            return {"regions": regions, "live": True, "mode": "live-static", "instant": "" if regions else "instant:no-static-regions"}
        return {"regions": [host], "live": False, "mode": "full", "instant": ""}

    def _estimate_bytes(self, regions) -> int:
        """ZH: 估算快照字节数（含 DPR），用于大屏/高 DPI 内存上限。 EN: Estimate snapshot bytes including DPR for the large-screen/high-DPI memory cap."""
        total = 0
        for widget in regions:
            try:
                dpr = float(widget.devicePixelRatioF()) or 1.0
                total += int(widget.width() * dpr) * int(widget.height() * dpr) * 4
            except Exception:
                pass
        return total

    def _grab_layers(self, regions, host):
        """ZH: 在应用新主题前从宿主按区域抓取旧外观合成像素（含底图，避免透明子控件漏出新主题）；失败返回空列表。 EN: Capture composited old-appearance pixels from the host region before applying the new theme (includes background, so transparent child widgets never leak the new theme); empty list on failure."""
        layers = []
        host_rect = host.rect()
        for widget in regions:
            try:
                if widget is not host and not (widget is host or host.isAncestorOf(widget)):
                    continue
                if not widget.isVisible() or widget.width() <= 0 or widget.height() <= 0:
                    continue
                pos = widget.mapTo(host, QPoint(0, 0)) if widget is not host else QPoint(0, 0)
                rect = QRect(pos, widget.size())
                clipped = rect.intersected(host_rect)
                if clipped.isEmpty():
                    continue
                pix = host.grab(clipped)
                if pix is None or pix.isNull():
                    continue
                layers.append({"pixmap": pix, "rect": clipped, "widget": widget})
            except Exception:
                continue
        return layers

    def _instant(self, reason: str, key: str, persist: bool, old_key: str, extra=None) -> dict:
        """ZH: 即时切换路径：结束旧动画、应用目标主题一次并返回摘要。 EN: Instant path: finish any old animation, apply the target theme once and return a summary."""
        if self._reverse_mode and self._preview_active:
            # ZH: 反向取消尚未完成时若需即时切换，先回到原始主题并清理会话，避免保留旧候选。 EN: If an instant switch interrupts an unfinished reverse cancel, settle at the origin and clear the session first.
            self._finish_internal(emit=False, clear_preview=True)
        else:
            self.finish()
        applied = True
        error = ""
        try:
            if self._apply_theme is not None:
                self._applying = True
                self._call_apply(key, persist=persist)
        except Exception as exc:
            applied = False
            error = type(exc).__name__ + ": " + str(exc)
        finally:
            self._applying = False
        summary = {"animated": False, "reason": reason, "old": old_key, "new": key,
                   "persist": bool(persist), "duration_ms": 0, "applied": applied, "error": error}
        if extra:
            summary.update(extra)
        self._last_summary = dict(summary)
        return summary

    def apply(self, key: str, persist: bool = True, *, old_key=None, restore: bool = False,
              first_launch=None, instant=None, fast=None, preview: bool = False, origin_key=None) -> dict:
        """ZH: 应用主题并（条件允许时）播放固定向右揭色。old_key 缺省取宿主 theme_id；restore/首次启动/高对比/减少动态/同一外观/内存超限/关闭动效时即时；返回含 applied/animated/reason 的摘要。

        EN: Apply a theme and play the fixed left-to-right reveal when allowed. old_key defaults to the host theme_id; restore/first launch/high contrast/reduced motion/same appearance/memory cap/disabled motion switch instantly; returns a summary with applied/animated/reason."""
        host = self._host
        if host is None or self._apply_theme is None:
            return {"animated": False, "reason": "instant:no-host", "old": str(old_key or ""), "new": str(key or ""),
                    "persist": bool(persist), "duration_ms": 0, "applied": False, "error": "host unavailable"}
        key = str(key or "")
        old = str(old_key) if old_key is not None else str(getattr(host, "theme_id", "") or "")
        if preview:
            return self._apply_preview(key, old, origin_key=origin_key, instant=instant, fast=fast)
        if self._preview_active and self._pending_preview is None:
            # ZH: 普通应用覆盖试色会话：先收尾动画并清除会话，再按常规流程应用。 EN: A regular apply supersedes any preview session: finish its animation and clear the session before the normal path.
            if self._animating:
                self.finish()
            self._clear_preview_session()
        self._wire_screen_signal()
        # ZH: 同一主题/同一实际配色不闪回，只把设置写入一次。
        # EN: Same theme or identical resolved colours never flashes; settings are written once.
        old_data, new_data = self._theme_data(old), self._theme_data(key)
        if old == key or (old_data and new_data and old_data.get("colors") == new_data.get("colors")):
            return self._instant("instant:same-appearance", key, persist, old)
        old_kind = str(old_data.get("kind", "") or self._kind_of(old))
        new_kind = str(new_data.get("kind", "") or "")
        try:
            from ..theme_contract import is_high_contrast_kind
            is_hc = is_high_contrast_kind(old_kind) or is_high_contrast_kind(new_kind)
        except Exception:
            is_hc = str(old_kind).startswith("hc") or str(new_kind).startswith("hc")
        if instant is True:
            return self._instant("instant:requested", key, persist, old)
        if not self._enabled or fast:
            return self._instant("instant:disabled", key, persist, old)
        if restore:
            return self._instant("instant:restore", key, persist, old)
        if not old:
            return self._instant("instant:first-launch", key, persist, old)
        launch = self._looks_first_launch() if first_launch is None else bool(first_launch)
        if launch and instant is not False:
            return self._instant("instant:first-launch", key, persist, old)
        if is_hc:
            return self._instant("instant:high-contrast", key, persist, old)
        try:
            reduced = bool(self._reduced_motion_provider())
        except Exception:
            reduced = False
        if reduced and instant is not False:
            return self._instant("instant:reduced-motion", key, persist, old)
        plan = self._plan_regions()
        if plan.get("instant"):
            return self._instant(plan["instant"], key, persist, old)
        regions = plan.get("regions") or []
        estimate = self._estimate_bytes(regions)
        if self._max_bytes and estimate > self._max_bytes:
            # ZH: 整窗快照超限时降到静态区域；静态区域仍超限则即时，优先保证实时性。
            # EN: Whole-window capture over budget falls back to static regions; if static regions still exceed it, go instant to protect real-time behaviour.
            fallback = default_static_regions(host) if plan.get("mode") == "full" else []
            if fallback and self._estimate_bytes(fallback) <= self._max_bytes:
                regions = fallback
                plan = dict(plan, regions=regions, mode="memory-static")
            else:
                return self._instant("instant:memory-cap", key, persist, old, {"estimated_bytes": estimate})
        # ZH: 先抓旧外观（只抓本窗口静态区域），再保证目标主题只应用一次。
        # EN: Capture old appearance first (only this window's static regions), then apply the target theme exactly once.
        self.finish()
        try:
            layers = self._grab_layers(regions, host)
        except Exception:
            layers = []
        if not layers:
            return self._instant("instant:capture-failed", key, persist, old)
        try:
            self._applying = True
            self._call_apply(key, persist=persist)
        except Exception as exc:
            self._applying = False
            layers.clear()
            summary = {"animated": False, "reason": "failed:apply", "old": old, "new": key,
                       "persist": bool(persist), "duration_ms": 0, "applied": False,
                       "error": type(exc).__name__ + ": " + str(exc)}
            self._last_summary = dict(summary)
            return summary
        finally:
            self._applying = False
        try:
            self._start_reveal(layers, host, key, persist, old, plan)
        except Exception as exc:
            layers.clear()
            self.finish()
            return self._instant("instant:animation-failed", key, persist, old,
                                 {"error": type(exc).__name__ + ": " + str(exc)})
        summary = {"animated": True, "reason": "reveal", "old": old, "new": key,
                   "persist": bool(persist), "duration_ms": self._duration_ms, "applied": True,
                   "mode": plan.get("mode", "full"),
                   "regions": [list(layer["rect"].getRect()) for layer in layers]}
        self._last_summary = dict(summary)
        return summary

    def _apply_preview(self, key: str, old: str, *, origin_key=None, instant=None, fast=None) -> dict:
        """ZH: 工作台试色：persist 永远为 False；保留原始模式 O，A→B→C 后取消直接 C→A；已显示原主题时选回原主题走反向揭示。 EN: Workbench preview: never persists, keeps original mode O so cancel goes C→A directly, and selecting the displayed original restores through the reverse path."""
        origin = str(origin_key or self._session_origin_key or old)
        if self._preview_active:
            origin = str(self._session_origin_key or origin)
            if key == origin:
                return self.cancel_preview(origin)
            if key == self._session_preview_key and old == key:
                return self._instant("instant:same-appearance", key, False, old,
                                     {"preview": True, "origin": origin})
        old_data, new_data = self._theme_data(old), self._theme_data(key)
        if old == key or (old_data and new_data and old_data.get("colors") == new_data.get("colors")):
            summary = self._instant("instant:same-appearance", key, False, old,
                                    {"preview": True, "origin": origin})
            if summary.get("applied"):
                self._set_preview_session(origin, key)
            return summary
        self._pending_preview = {"origin": origin}
        try:
            summary = self.apply(key, persist=False, old_key=old, restore=False,
                                 first_launch=False, instant=instant, fast=fast)
        finally:
            self._pending_preview = None
        summary["preview"] = True
        summary["origin"] = origin
        if summary.get("applied"):
            self._set_preview_session(origin, key)
        self._last_summary = dict(summary)
        return summary

    def commit_preview(self, key: str = "") -> dict:
        """ZH: 确认试色：宿主已显示候选，只结束同一正向过渡并清空会话；不重播、不反向、不写设置（持久化由主窗口完成一次）。 EN: Commit preview: the host already shows the candidate; finish the same forward reveal and clear the session; no replay, no reverse, no settings write (the window persists once)."""
        if not self._preview_active:
            return {"animated": False, "reason": "commit:none", "committed": False}
        candidate = str(key or self._session_preview_key or getattr(self._host, "theme_id", "") or "")
        origin = str(self._session_origin_key or "")
        if self._reverse_mode:
            return {"animated": False, "reason": "commit:while-reverse", "committed": False, "new": candidate}
        self._finish_internal(emit=False, clear_preview=True)
        summary = {"animated": False, "reason": "commit", "old": origin, "new": candidate,
                   "persist": True, "duration_ms": 0, "applied": True, "error": "", "preview": True, "origin": origin}
        self._last_summary = dict(summary)
        try:
            if self._host is not None:
                self._host.update()
        except Exception:
            pass
        return summary

    def cancel_preview(self, origin_key=None) -> dict:
        """ZH: 取消试色：从当前进度反向退回原主题模式 O，候选快照在左、原主题在右；无试色时不播放动画。 EN: Cancel preview: retract from the current progress back to original mode O, candidate snapshot on the left and original on the right; no animation without an active preview."""
        host = self._host
        if not self._preview_active or host is None or self._apply_theme is None:
            return {"animated": False, "reason": "cancel:none", "applied": False, "persist": False}
        origin = str(origin_key or self._session_origin_key or getattr(host, "theme_id", "") or "")
        candidate = str(self._session_preview_key or getattr(host, "theme_id", "") or "")
        p = float(self._progress)
        if not self._animating and not self._reverse_mode:
            p = 1.0
        cand_data, orig_data = self._theme_data(candidate), self._theme_data(origin)
        same = candidate == origin or (cand_data and orig_data and cand_data.get("colors") == orig_data.get("colors"))
        if same or p <= 0.001 or not self._enabled or self._duration_ms <= 0:
            self._finish_internal(emit=False, clear_preview=True)
            summary = self._instant("instant:restore", origin, False, candidate, {"preview": True})
            self._clear_preview_session()
            return summary
        plan = self._plan_regions()
        regions = plan.get("regions") or []
        estimate = self._estimate_bytes(regions)
        if self._max_bytes and estimate > self._max_bytes:
            self._finish_internal(emit=False, clear_preview=True)
            summary = self._instant("instant:memory-cap", origin, False, candidate, {"preview": True})
            self._clear_preview_session()
            return summary
        old_overlay = self._overlay
        if old_overlay is not None:
            old_overlay.hide()
        try:
            layers = self._grab_layers(regions, host) if regions else []
        except Exception:
            layers = []
        self._anim.stop()
        self._animating = False
        if old_overlay is not None:
            try:
                old_overlay.clear(); old_overlay.setParent(None); old_overlay.deleteLater()
            except Exception:
                pass
        self._overlay = None
        self._layers = []
        if not layers:
            self._finish_internal(emit=False, clear_preview=True)
            summary = self._instant("instant:restore", origin, False, candidate, {"preview": True})
            self._clear_preview_session()
            return summary
        try:
            self._applying = True
            self._call_apply(origin, persist=False)
        except Exception as exc:
            self._applying = False
            layers.clear()
            self._clear_preview_session()
            return {"animated": False, "reason": "failed:reverse-apply", "old": candidate, "new": origin,
                    "persist": False, "duration_ms": 0, "applied": False,
                    "error": type(exc).__name__ + ": " + str(exc)}
        finally:
            self._applying = False
        overlay = ThemeRevealOverlay(host)
        self._overlay = overlay
        self._layers = list(layers)
        self._old_key, self._new_key = candidate, origin
        self._reason = "reverse"
        self._reverse_mode = True
        self._reverse_from = p
        self._progress = p
        overlay.begin(layers, reverse=True, start_progress=p)
        self._animating = True
        self._started = time.perf_counter()
        dur = max(120, int(self._duration_ms * max(0.2, min(1.0, p))))
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.start()
        summary = {"animated": True, "reason": "reverse", "old": candidate, "new": origin,
                   "persist": False, "duration_ms": dur, "applied": True, "error": "",
                   "preview": True, "origin": origin,
                   "regions": [list(layer["rect"].getRect()) for layer in layers]}
        self._last_summary = dict(summary)
        return summary

    def _start_reveal(self, layers, host, key, persist, old, plan) -> None:
        """ZH: 建立覆盖层与单一动画时间源并开始揭色。 EN: Create the overlay and single animation time source and start revealing."""
        overlay = ThemeRevealOverlay(host)
        self._overlay = overlay
        self._layers = list(layers)
        self._old_key, self._new_key = old, key
        self._reason = "reveal"
        self._progress = 0.0
        self._reverse_mode = False
        overlay.begin(layers, reverse=False)
        self._animating = True
        self._started = time.perf_counter()
        self._anim.stop()
        self._anim.setDuration(self._duration_ms)
        self._anim.start()

    def _on_value(self, value) -> None:
        """ZH: 单一时间源每帧只更新覆盖层裁切进度，不重设 QSS/不重建控件。 EN: Each frame only updates the overlay clip progress from the single time source; no QSS resets or widget rebuilds."""
        if not self._animating:
            return
        try:
            eased = ease_reveal(float(value))
            self._progress = self._reverse_from * (1.0 - eased) if self._reverse_mode else eased
            if self._overlay is not None:
                self._overlay.set_progress(self._progress)
            self.progressChanged.emit(self._progress)
        except Exception:
            self.finish()

    def _on_anim_finished(self) -> None:
        """ZH: 动画正常结束：收尾并显示最终主题。 EN: Animation finished normally: clean up and show the final theme."""
        if self._animating:
            self._finish_internal(emit=True)

    def seek(self, progress) -> float:
        """ZH: 测试/取证用：暂停时间源并把覆盖层停在指定原始进度，返回缓动后的进度。 EN: For tests/evidence: pause the time source and hold the overlay at a raw progress; returns the eased progress."""
        if not self._animating:
            return 0.0
        try:
            self._anim.stop()
        except Exception:
            pass
        raw = max(0.0, min(1.0, float(progress)))
        self._progress = self._reverse_from * (1.0 - raw) if self._reverse_mode else ease_reveal(raw)
        if self._overlay is not None:
            self._overlay.set_progress(self._progress)
        self.progressChanged.emit(self._progress)
        return self._progress

    def _finish_internal(self, emit: bool = False, clear_preview: bool = False) -> dict:
        """ZH: 结束动画并删除临时覆盖层/快照，最终主题已由宿主应用。 EN: End the animation and delete the temporary overlay/snapshots; the host already shows the final theme."""
        was_animating = self._animating
        was_reverse = bool(self._reverse_mode)
        try:
            self._anim.stop()
        except Exception:
            pass
        overlay = self._overlay
        self._overlay = None
        if overlay is not None:
            try:
                overlay.clear()
                # ZH: 立即脱离宿主再延迟删除，快速连续切换时不会在子控件列表里短暂堆叠已隐藏旧覆盖层。 
                # EN: Detach from the host before deferred deletion so rapid consecutive switches never stack hidden old overlays in the child list.
                overlay.setParent(None)
                overlay.deleteLater()
            except Exception:
                pass
        self._layers = []
        self._animating = False
        self._reverse_mode = False
        if was_reverse:
            self._progress = 0.0
            self._clear_preview_session()
        elif was_animating:
            self._progress = 1.0
        if clear_preview:
            self._clear_preview_session()
        summary = dict(self._last_summary)
        if emit and was_animating:
            try:
                self.revealFinished.emit(summary)
            except Exception:
                pass
        return summary

    def finish(self) -> dict:
        """ZH: 立即结束揭色并显示最终状态（窗口缩放/跨屏/切语言/退出/中断时调用）。 EN: Finish the reveal immediately and show the final state (resize/screen change/language switch/exit/interruption)."""
        summary = self._finish_internal(emit=False)
        try:
            if self._overlay is None and self._host is not None:
                self._host.update()
        except Exception:
            pass
        return summary

    def cancel(self) -> dict:
        """ZH: 结束正向揭色并显示最终状态（旧接口）；试色取消请用 cancel_preview。 EN: Finish a forward reveal and show the final state (legacy helper); use cancel_preview to undo a preview."""
        return self.finish()

    def eventFilter(self, obj, event):
        """ZH: 宿主事件监听：缩放/移动/最小化/关闭/跨屏/退出结束动画；非本模块触发的样式或语言变化结束动画并保留最终主题。 EN: Host event filter: resize/move/minimise/close/screen change/exit finish the animation; style or language changes not caused by this module finish it with the final theme kept."""
        try:
            if obj is not self._host:
                return False
            etype = event.type()
            if etype in (QEvent.Resize, QEvent.Move, QEvent.WindowStateChange, QEvent.Hide, QEvent.Close,
                         getattr(QEvent, "ScreenChangeInternal", QEvent.None_)):
                if self._animating:
                    self.finish()
                return False
            if etype == QEvent.Destroy:
                self._finish_internal(emit=False)
                self._host = None
                return False
            if etype == QEvent.StyleChange and not self._applying:
                # ZH: 其他路径（如切语言重放主题）改样式时立即收尾，避免旧覆盖层残留。
                # EN: When another path (e.g. language retranslation reapplying the theme) changes styles, finish at once so no stale overlay remains.
                if self._animating:
                    self.finish()
                return False
            if etype in (QEvent.LanguageChange, getattr(QEvent, "ApplicationLanguageChange", QEvent.None_)):
                if self._animating:
                    self.finish()
                return False
        except Exception:
            pass
        return False
