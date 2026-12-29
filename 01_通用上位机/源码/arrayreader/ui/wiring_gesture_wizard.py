"""ZH: 10B 划线自动识别接线向导（可嵌入面板 + 对话框 + 宿主协议），支持 13 大板接小阵列。
     - GestureHost / EngineGestureHost：宿主协议与 Engine 适配器。原始帧通过
       Engine.add_data_listener(cb)（签名 cb(board, session, codes, frame, now_mono, wall)）进入；
       向导只启动/停止自己创建的临时会话，复用已有连续流时只读，绝不停止/换速用户会话，不建记录。
     - GestureGuideWidget：带起点、方向箭头、移动亮点的阵列示意（横划/竖划/L 形核对/重放）。
     - ChannelChipGrid / 结果区：板端顺序与识别后并排，突出漏检/待复核/多余/未接通道，显示变化根数。
     - GestureWizardPanel：摆正 → 基线（≥1 s/≥10 帧）→ 横划 → 竖划 → 独立 L 形核对 → 确认应用；
       缺证据禁止一键应用；支持只重划一轴、反向慢划、手工补齐后重做核对、轴互换/未接通道显式确认、
       另存预设与取消。小阵列目标尺寸与已知/未知活动通道集合均为显式选择，绝不静默取最强 N 根。
     - GestureWizardDialog：模态/非模态外壳；不修改既有接线，只有用户点击“应用到本板”才调用宿主。

    EN: 10B swipe-based wiring recognition wizard (embeddable panel + dialog + host protocol) with
        13 small-array support.  Raw frames arrive through Engine.add_data_listener(cb) with the
        signature cb(board, session, codes, frame, now_mono, wall); the wizard starts/stops only
        its own temporary session, reuses an existing stream read-only, never stops or changes the
        user session rate, and never creates recordings/drafts.  It shows one main prompt per step,
        an array guide with start dot/direction arrow/moving highlight, side-by-side board order vs
        recognized order, highlights missing/uncertain channels, requires an independent L-path
        check and explicit confirmations (axis swap, unused channels) before apply.  Missing evidence
        can never be one-click applied; one-axis retry, reverse retry, manual fix + redo check, save
        preset and cancel are supported.  Small-sensor targets and known/unknown active channel sets
        are explicit; the strongest N channels are never silently chosen.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from ..i18n import tr as _tr
from .. import wiring_gesture as WG
from ..wiring_gesture import (
    AXIS_CHECK, AXIS_HORIZONTAL, AXIS_VERTICAL, GROUP_COL, GROUP_ROW, ConnectionPolicy,
    GestureConfig, GestureFrame, GestureSimConfig, WiringCandidate, build_connection_policy,
    candidate_from_mapping_dict, candidate_set_axis_swap_confirmed, candidate_set_check,
    candidate_set_unused_confirmed, gesture_frame_from_engine, merge_axis_runs,
)

# ---------------------------------------------------------------------------
# States | ZH: 向导状态
# ---------------------------------------------------------------------------
STATE_SETUP = "setup"
STATE_BASELINE = "baseline"
STATE_SWIPE_H = "swipe_horizontal"
STATE_SWIPE_V = "swipe_vertical"
STATE_CHECK = "check"
STATE_RESULT = "result"
STATE_APPLIED = "applied"
STATE_CANCELLED = "cancelled"
STATE_ABORTED = "aborted"

STEP_INDEX = {STATE_SETUP: 0, STATE_BASELINE: 1, STATE_SWIPE_H: 2, STATE_SWIPE_V: 3, STATE_CHECK: 4, STATE_RESULT: 5}

# Default palette (embedded app theme stylesheet may override) | ZH: 默认调色板
COLORS = {
    "bg": "#F3F3F3", "panel": "#FFFFFF", "panelAlt": "#F8F8FA", "border": "#CFCFCF",
    "text": "#232323", "weak": "#535B66", "accent": "#0067B5", "onAccent": "#FFFFFF",
    "ok": "#176B43", "okBg": "#E7F4EC", "warn": "#894B00", "warnBg": "#FFF3E0",
    "error": "#B42318", "errorBg": "#FDECEA", "muted": "#6B7280", "chip": "#E8EEF5",
    "guide": "#EAF2FB", "guideLine": "#B9D3EC", "start": "#0B7A3E", "dot": "#E06C00",
}


def _rgb(value: str) -> tuple:
    s = str(value or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except Exception:
        return 128, 128, 128


def _luminance(value: str) -> float:
    r, g, b = _rgb(value)
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _readable_on(bg: str, colors: Mapping) -> str:
    bg_l = _luminance(bg)
    def ratio(c):
        l1, l2 = max(_luminance(c), bg_l), min(_luminance(c), bg_l)
        return (l1 + 0.05) / (l2 + 0.05)
    return max((colors.get("text", "#232323"), colors.get("onAccent", "#FFFFFF")), key=ratio)


# ---------------------------------------------------------------------------
# Small helpers | ZH: 小工具
# ---------------------------------------------------------------------------
def parse_channel_list(text: str, dim: int) -> tuple:
    """ZH: 解析活动通道文本（如 “1-5,7,8,10,12”）；空文本返回 ()。越界/重复抛 ValueError。
    EN: Parse an active-channel text (e.g. "1-5,7,8,10,12"); empty returns (). Out of range/duplicates raise ValueError."""
    raw = str(text or "").strip().replace("，", ",").replace("、", ",").replace(";", ",").replace(" ", ",")
    if not raw:
        return ()
    out: list = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*[-~–]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b:
                a, b = b, a
            vals = list(range(a, b + 1))
        else:
            if not re.fullmatch(r"\d+", part):
                raise ValueError(_tr("ui.gesture.error.channel_parse", text=part))
            vals = [int(part)]
        for v in vals:
            if not (1 <= v <= int(dim)):
                raise ValueError(_tr("ui.gesture.error.channel_range", channel=v, dim=dim))
            if v in out:
                raise ValueError(_tr("ui.gesture.error.channel_duplicate", channel=v))
            out.append(int(v))
    return tuple(sorted(out))


def format_channel_list(values: Sequence, prefix: str = "", *, limit: int = 40) -> str:
    """ZH: 通道列表紧凑文本（连续段用 “a-b”，可选前缀如 R/C）。 EN: Compact channel list text (runs become "a-b", optional R/C prefix)."""
    vals = sorted(int(v) for v in (values or ()))
    if not vals:
        return "—"
    runs: list = []
    start = prev = vals[0]
    for v in vals[1:]:
        if v == prev + 1:
            prev = v
            continue
        runs.append((start, prev))
        start = prev = v
    runs.append((start, prev))
    parts = [f"{prefix}{a}" if a == b else f"{prefix}{a}-{prefix}{b}" for a, b in runs]
    text = ", ".join(parts)
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


def unused_of(connected: Sequence, dim: int) -> tuple:
    "ZH: 板端未用通道（已接集合的补集）。 EN: Unused board channels (complement of the connected set)."
    used = set(int(v) for v in (connected or ()))
    return tuple(i + 1 for i in range(int(dim)) if (i + 1) not in used)


def validate_sensor_target(board_rows: int, board_cols: int, target_rows: int, target_cols: int,
                           connected_rows: Optional[Sequence] = None,
                           connected_cols: Optional[Sequence] = None) -> tuple:
    """ZH: 校验小阵列目标尺寸/活动集合（按行、列分别校验容量；13×8 在 12×12 上拒绝）。
    EN: Validate the small-sensor target size/active sets (per-axis capacity; 13x8 is rejected on 12x12)."""
    br, bc = int(board_rows), int(board_cols)
    tr, tc = int(target_rows), int(target_cols)
    if not (1 <= tr <= max(br, bc)) or not (1 <= tc <= max(br, bc)):
        return False, _tr("ui.gesture.error.size_range")
    if tr > br and tr > bc:
        return False, _tr("ui.gesture.error.size_capacity_rows", rows=tr, board_rows=br, board_cols=bc)
    if tc > bc and tc > br:
        return False, _tr("ui.gesture.error.size_capacity_cols", cols=tc, board_rows=br, board_cols=bc)
    if connected_rows is not None:
        cr = tuple(sorted(int(v) for v in connected_rows))
        if len(cr) != tr:
            return False, _tr("ui.gesture.error.connected_rows_count", count=len(cr), target=tr)
        if len(set(cr)) != len(cr) or any(not (1 <= v <= br) for v in cr):
            return False, _tr("ui.gesture.error.connected_rows_range", board_rows=br)
    if connected_cols is not None:
        cc = tuple(sorted(int(v) for v in connected_cols))
        if len(cc) != tc:
            return False, _tr("ui.gesture.error.connected_cols_count", count=len(cc), target=tc)
        if len(set(cc)) != len(cc) or any(not (1 <= v <= bc) for v in cc):
            return False, _tr("ui.gesture.error.connected_cols_range", board_cols=bc)
    return True, ""


def coerce_known_channels(values, dim: int) -> Optional[tuple]:
    """ZH: 归一化“已知活动通道集合”输入：接受一基整数序列、带 R/C 前缀的标签（如 R1/R5）、或通道文本
    （如 “1-5,7,8,10,12”）；校验范围/重复并返回排序元组；None 返回 None。
    EN: Normalise a known active-channel set: accepts 1-based ints, R/C-prefixed labels (e.g. R1/R5), or
    channel text such as “1-5,7,8,10,12”; validates range/duplicates and returns a sorted tuple; None stays None."""
    if values is None:
        return None
    if isinstance(values, str):
        text = re.sub(r"(?i)(?<![0-9])[rc]\s*(?=[0-9])", "", values.strip())
        return parse_channel_list(text, dim)
    parts: list = []
    try:
        items = list(values)
    except TypeError as exc:
        raise ValueError(_tr("ui.gesture.error.channel_parse", text=repr(values))) from exc
    for v in items:
        if isinstance(v, str):
            s = re.sub(r"(?i)(?<![0-9])[rc]\s*(?=[0-9])", "", v.strip())
            if not s:
                continue
            parts.append(s)
        else:
            parts.append(str(int(v)))
    return parse_channel_list(",".join(parts), dim)


def _fmt_seconds(value) -> str:
    try:
        f = float(value)
    except Exception:
        return "—"
    return str(int(f)) if abs(f - round(f)) < 1e-6 else f"{f:.1f}"


def _fmt_rate(value) -> str:
    try:
        f = float(value)
    except Exception:
        return "—"
    if f <= 0:
        return "—"
    return str(int(round(f))) if abs(f - round(f)) < 0.05 else f"{f:.1f}"


def reason_text(code: str) -> str:
    "ZH: 原因代码翻译（未收录时回退原码，不虚构成功）。 EN: Reason code translation (falls back to the raw code; never fakes success)."
    key = "ui.gesture.reason." + str(code)
    txt = _tr(key)
    return str(code) if txt == "[" + key + "]" else str(txt)


def guidance_text(code: str) -> str:
    "ZH: 指引代码翻译。 EN: Guidance code translation."
    key = "ui.gesture.guidance." + str(code)
    txt = _tr(key)
    return str(code) if txt == "[" + key + "]" else str(txt)


# ---------------------------------------------------------------------------
# Host protocol | ZH: 宿主协议
# ---------------------------------------------------------------------------
class GestureHost:
    """ZH: 向导宿主协议（默认空实现；MainWindow/Engine 适配见 EngineGestureHost 与 LEAD_INTEGRATION.md）。
    向导只通过该协议启动/停止自己拥有的临时会话、订阅原始帧、应用候选与保存预设；
    绝不直接操作硬件、录制器或其它板卡。
    EN: Wizard host protocol (safe defaults; MainWindow/Engine adapter in EngineGestureHost and
    LEAD_INTEGRATION.md).  The wizard only starts/stops the temporary session it owns, subscribes to
    raw frames, applies candidates and saves presets through this protocol; it never touches hardware,
    recorders or other boards directly."""

    def snapshot(self) -> dict:
        return {"available": False, "board_key": "", "label": "", "source": "", "rows": 0, "cols": 0,
                "rate_hz": 0.0, "state": "idle", "session_active": False, "session_sid": None,
                "session_mhz": 0, "generation": 0, "direction": 1, "recording": False,
                "locked_reason": "", "recommended_rate_hz": None, "can_reuse": False}

    def subscribe(self, callback) -> bool:
        return False

    def unsubscribe(self, callback) -> bool:
        return False

    def start_capture(self, rate_hz: float) -> tuple:
        return False, _tr("ui.gesture.error.host_not_configured")

    def stop_capture(self, sid: int) -> tuple:
        return False, _tr("ui.gesture.error.host_not_configured")

    def apply_candidate(self, candidate: WiringCandidate) -> tuple:
        return False, _tr("ui.gesture.error.host_not_configured")

    def save_preset(self, candidate: WiringCandidate, name: str) -> tuple:
        return False, _tr("ui.gesture.error.host_not_configured")

    def manual_edit(self, candidate: Optional[WiringCandidate] = None):
        return None

    def notify(self, level: str, text: str):
        return None


class EngineGestureHost(GestureHost):
    """ZH: Engine 适配器：原始帧经 Engine.add_data_listener(cb) 以
    cb(board, session, codes, frame, now_mono, wall) 进入；临时会话通过 Engine.start_capture/stop_capture
    启动/停止，只停止自己启动且 sid 仍一致的会话；不建记录、不碰其它板。应用/预设/手工入口由回调注入。
    EN: Engine adapter: raw frames enter via Engine.add_data_listener(cb) with
    cb(board, session, codes, frame, now_mono, wall); the temporary session uses
    Engine.start_capture/stop_capture and is stopped only when it was started here and the sid still
    matches; it never records and never touches other boards.  Apply/preset/manual handlers are injected."""

    def __init__(self, engine, board_key: str, *, label: str = "", mode: int = 2, direction: int = 1,
                 rate_hz: float = 100.0, recommended_rate_hz: Optional[float] = None,
                 recommended_rate_provider: Optional[Callable] = None,
                 apply_handler: Optional[Callable] = None,
                 preset_handler: Optional[Callable] = None,
                 manual_handler: Optional[Callable] = None,
                 rate_setter: Optional[Callable] = None,
                 target_rows: Optional[int] = None, target_cols: Optional[int] = None,
                 known_rows=None, known_cols=None, active_mode: Optional[str] = None):
        self.engine = engine
        self.board_key = str(board_key or "")
        self.label = str(label or "")
        self.mode = int(mode)
        self.direction = int(direction or 1)
        self.default_rate_hz = float(rate_hz)
        self.recommended_rate_hz = recommended_rate_hz
        self.recommended_rate_provider = recommended_rate_provider
        self.apply_handler = apply_handler
        self.preset_handler = preset_handler
        self.manual_handler = manual_handler
        self.rate_setter = rate_setter
        self._started_key: Optional[str] = None
        self._started_sid: Optional[int] = None
        self._started_mhz: int = 0
        self._stopping = False
        # Optional small-array target + known active channels (P1: 9x9 on 12x12 must open as 9x9).
        # ZH: 可选小阵列目标尺寸与已知活动通道；宿主传入后向导按 9×9 预填，不再被 INFO 12×12 覆盖。
        self.target_rows = None if target_rows is None else int(target_rows)
        self.target_cols = None if target_cols is None else int(target_cols)
        self.known_rows = known_rows
        self.known_cols = known_cols
        self.active_mode = str(active_mode) if active_mode else None

    def configure_target(self, *, target_rows: Optional[int] = None, target_cols: Optional[int] = None,
                         known_rows=None, known_cols=None, active_mode: Optional[str] = None):
        "ZH: 配置该宿主上报给向导的小阵列目标尺寸与已知通道集合（None 清除）。 EN: Configure the small-array target size and known channel sets reported to the wizard (None clears)."""
        self.target_rows = None if target_rows is None else int(target_rows)
        self.target_cols = None if target_cols is None else int(target_cols)
        self.known_rows = known_rows
        self.known_cols = known_cols
        self.active_mode = str(active_mode) if active_mode else None
        return {"target_rows": self.target_rows, "target_cols": self.target_cols,
                "known_rows": None if known_rows is None else list(known_rows) if not isinstance(known_rows, str) else known_rows,
                "known_cols": None if known_cols is None else list(known_cols) if not isinstance(known_cols, str) else known_cols,
                "active_mode": self.active_mode}

    def _board(self):
        return getattr(self.engine, "boards", {}).get(self.board_key)

    def snapshot(self) -> dict:
        b = self._board()
        if b is None:
            return {**GestureHost.snapshot(self), "available": False, "board_key": self.board_key}
        info = getattr(b, "info", None)
        s = getattr(b, "session", None) if getattr(b, "session", None) is not None and getattr(b.session, "active", False) else None
        state = str(getattr(b, "state", "idle") or "idle")
        session_active = s is not None
        sid = int(s.sid) if s is not None else None
        mhz = int(getattr(s, "mhz_ack", 0) or getattr(s, "mhz_req", 0) or 0) if s is not None else 0
        rate_hz = (mhz / 1000.0) if mhz > 0 else 0.0
        generation = 0
        try:
            port = self.engine.ports.get(s.owner_port) if s is not None else None
            generation = int(getattr(port, "generation", 0) or 0) if port is not None else 0
        except Exception:
            generation = 0
        locked = str(getattr(b, "conflict", "") or getattr(b, "readonly_reason", "") or "")
        if getattr(b, "rate_change", None) is not None:
            locked = locked or _tr("ui.gesture.locked.rate_change")
        rec = self.recommended_rate_hz
        if callable(self.recommended_rate_provider):
            try:
                rec = self.recommended_rate_provider(self.board_key, b)
            except Exception:
                rec = self.recommended_rate_hz
        if rec is None:
            rec = rate_hz if rate_hz > 0 else self.default_rate_hz
        out = {
            "available": bool(info is not None),
            "board_key": self.board_key,
            "label": self.label or str(getattr(b, "alias", "") or self.board_key),
            "source": str(getattr(b, "source", "") or ""),
            "rows": int(getattr(info, "rows", 0) or 0) if info is not None else 0,
            "cols": int(getattr(info, "cols", 0) or 0) if info is not None else 0,
            "rate_hz": rate_hz, "state": state, "session_active": session_active,
            "session_sid": sid, "session_mhz": mhz, "generation": generation,
            "direction": self.direction, "recording": getattr(b, "recorder", None) is not None,
            "locked_reason": locked, "recommended_rate_hz": rec,
            "can_reuse": bool(session_active and state == "capturing" and rate_hz > 0),
            "config_rate_hz": self.default_rate_hz,
        }
        if self.target_rows is not None or self.target_cols is not None:
            out["target_rows"] = self.target_rows
            out["target_cols"] = self.target_cols
        if self.known_rows is not None:
            out["known_rows"] = self.known_rows if isinstance(self.known_rows, str) else list(self.known_rows)
        if self.known_cols is not None:
            out["known_cols"] = self.known_cols if isinstance(self.known_cols, str) else list(self.known_cols)
        if self.active_mode:
            out["active_mode"] = self.active_mode
        return out

    def subscribe(self, callback) -> bool:
        if not callable(callback) or self.engine is None:
            return False
        add = getattr(self.engine, "add_data_listener", None)
        return bool(add(callback)) if callable(add) else False

    def unsubscribe(self, callback) -> bool:
        rem = getattr(self.engine, "remove_data_listener", None)
        return bool(rem(callback)) if callable(rem) else False

    def start_capture(self, rate_hz: float) -> tuple:
        b = self._board()
        if b is None:
            return False, _tr("ui.gesture.error.board_missing")
        if getattr(b, "info", None) is None:
            return False, _tr("ui.gesture.error.board_not_ready")
        if getattr(b, "conflict", "") or getattr(b, "readonly_reason", ""):
            return False, str(getattr(b, "conflict", "") or getattr(b, "readonly_reason", ""))
        if getattr(b, "recorder", None) is not None:
            return False, _tr("ui.gesture.error.recording_busy")
        st = str(getattr(b, "state", "idle") or "idle")
        if st != "idle" or (getattr(b, "session", None) is not None and getattr(b.session, "active", False)):
            return False, _tr("ui.gesture.error.board_busy", state=st)
        if getattr(b, "rate_change", None) is not None:
            return False, _tr("ui.gesture.error.rate_change_busy")
        try:
            f = float(rate_hz)
        except Exception:
            return False, _tr("ui.gesture.error.rate_invalid")
        if not math.isfinite(f) or f <= 0:
            return False, _tr("ui.gesture.error.rate_invalid")
        mhz = int(round(f * 1000.0))
        try:
            validator = getattr(self.engine, "validate_rate", None)
            if callable(validator):
                v = validator(self.board_key, mhz, self.mode, self.direction)
                if getattr(v, "ok", True) is False:
                    return False, _tr("ui.gesture.error.rate_unsupported", rate=_fmt_rate(f))
        except Exception:
            pass
        try:
            start = getattr(self.engine, "start_capture", None)
            if not callable(start):
                return False, _tr("ui.gesture.error.host_not_configured")
            ok, msg = start(self.board_key, mode=self.mode, single=False, mhz=mhz, direction=self.direction)
        except Exception as exc:
            return False, str(exc)
        if ok:
            self._started_key = self.board_key
            self._started_sid = None
            self._started_mhz = mhz
            self._stopping = False
            if callable(self.rate_setter):
                try:
                    self.rate_setter(f)
                except Exception:
                    pass
        return bool(ok), str(msg or "")

    def stop_capture(self, sid: int) -> tuple:
        b = self._board()
        if b is None:
            return False, _tr("ui.gesture.error.board_missing")
        s = getattr(b, "session", None)
        if self._started_key != self.board_key:
            return False, _tr("ui.gesture.error.not_owned")
        if s is None or not getattr(s, "active", False):
            return True, _tr("ui.gesture.info.already_stopped")
        if self._started_sid is not None and int(s.sid) != int(sid):
            return False, _tr("ui.gesture.error.not_owned")
        if self._started_sid is not None and int(s.sid) != int(self._started_sid):
            return False, _tr("ui.gesture.error.not_owned")
        if self._stopping:
            return True, _tr("ui.gesture.info.stop_requested")
        self._stopping = True
        try:
            stop = getattr(self.engine, "stop_capture", None)
            ok, msg = stop(self.board_key) if callable(stop) else (False, _tr("ui.gesture.error.host_not_configured"))
        except Exception as exc:
            self._stopping = False
            return False, str(exc)
        if ok:
            self._started_key = None
            self._started_sid = None
        return bool(ok), str(msg or "")

    def observe_owned(self, sid: int):
        "ZH: 记录自己启动会话的 sid（ACK 后/首帧确认）；后续只允许停止该 sid。 EN: Remember the sid of the session started here (after ACK/first frame); only that sid may be stopped."
        if self._started_key == self.board_key and self._started_sid is None:
            self._started_sid = int(sid)

    def apply_candidate(self, candidate: WiringCandidate) -> tuple:
        if callable(self.apply_handler):
            try:
                res = self.apply_handler(candidate)
                if isinstance(res, tuple):
                    return bool(res[0]), str(res[1] if len(res) > 1 else "")
                if isinstance(res, dict):
                    return bool(res.get("ok")), str(res.get("message", ""))
                return bool(res), ""
            except Exception as exc:
                return False, str(exc)
        return False, _tr("ui.gesture.error.apply_not_configured")

    def save_preset(self, candidate: WiringCandidate, name: str) -> tuple:
        if callable(self.preset_handler):
            try:
                res = self.preset_handler(candidate, name)
                if isinstance(res, tuple):
                    return bool(res[0]), str(res[1] if len(res) > 1 else "")
                return bool(res), ""
            except Exception as exc:
                return False, str(exc)
        return False, _tr("ui.gesture.error.preset_not_configured")

    def manual_edit(self, candidate: Optional[WiringCandidate] = None):
        if callable(self.manual_handler):
            try:
                return self.manual_handler(candidate)
            except Exception:
                return None
        return None

    def notify(self, level: str, text: str):
        try:
            log = getattr(self.engine, "log", None)
            if callable(log):
                log(str(level or "INFO"), "gesture", str(text))
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Guide widget | ZH: 阵列示意（起点/方向箭头/移动亮点/重放）
# ---------------------------------------------------------------------------
class GestureGuideWidget(QWidget):
    """ZH: 阵列示意：每一步只显示一个主路径——起点、方向箭头与移动亮点；重放时显示实际热点轨迹。
    EN: Array guide: each step shows one main path - start dot, direction arrow and moving highlight; replay shows actual hot-cell trail."""

    def __init__(self, parent=None, *, colors: Optional[Mapping] = None):
        super().__init__(parent)
        self.colors = dict(COLORS if colors is None else colors)
        self.mode = "idle"
        self.sensor_rows = 12
        self.sensor_cols = 12
        self.progress = 0.0
        self.replay_points: list = []
        self.replay_index = 0
        self.covered = 0
        self.start_text = _tr("ui.gesture.guide.start")
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_guide(self, mode: str, *, sensor_rows: int, sensor_cols: int, progress: float = 0.0,
                  covered: int = 0):
        self.mode = str(mode or "idle")
        self.sensor_rows = max(1, int(sensor_rows))
        self.sensor_cols = max(1, int(sensor_cols))
        self.progress = max(0.0, min(1.0, float(progress)))
        self.covered = max(0, int(covered))
        self.start_text = _tr("ui.gesture.guide.start")
        self.update()

    def set_progress(self, fraction: float):
        self.progress = max(0.0, min(1.0, float(fraction)))
        self.update()

    def set_replay(self, points: Sequence[Optional[tuple]], index: int = 0, total_seconds: float = 0.0):
        self.mode = "replay"
        self.replay_points = [None if p is None else (int(p[0]), int(p[1])) for p in points]
        self.replay_index = max(0, min(int(index), max(0, len(self.replay_points) - 1)))
        self.update()

    def _grid_rect(self) -> QRectF:
        w, h = max(10.0, self.width() - 24.0), max(10.0, self.height() - 24.0)
        pad = 16.0
        cell = min((w - 2 * pad) / self.sensor_cols, (h - 2 * pad) / self.sensor_rows)
        cell = max(3.0, min(cell, 26.0))
        gw, gh = cell * self.sensor_cols, cell * self.sensor_rows
        x = (self.width() - gw) / 2.0
        y = (self.height() - gh) / 2.0
        return QRectF(x, y, gw, gh)

    def _cell_center(self, r: float, c: float) -> QPointF:
        rect = self._grid_rect()
        cw, ch = rect.width() / self.sensor_cols, rect.height() / self.sensor_rows
        return QPointF(rect.left() + (c + 0.5) * cw, rect.top() + (r + 0.5) * ch)

    def _l_points(self) -> tuple:
        ur, uc = self.sensor_rows, self.sensor_cols
        # ZH: 与模拟/核对路径同形：左上外沿 -> 顶行最右 -> 右列最下。 EN: Same shape as sim/check L path.
        p0 = QPointF(self._grid_rect().left() - 6.0, self._cell_center(0, 0).y())
        p1 = self._cell_center(0, uc - 1)
        p2 = QPointF(p1.x(), self._grid_rect().bottom() + 6.0)
        return p0, p1, p2

    def _path_point(self, fraction: float) -> QPointF:
        f = max(0.0, min(1.0, float(fraction)))
        if self.mode == "horizontal":
            r = (self.sensor_rows - 1) / 2.0
            return self._cell_center(r, -0.5 + self.sensor_cols * f)
        if self.mode == "vertical":
            c = (self.sensor_cols - 1) / 2.0
            return self._cell_center(-0.5 + self.sensor_rows * f, c)
        if self.mode == "check":
            p0, p1, p2 = self._l_points()
            l1 = math.hypot(p1.x() - p0.x(), p1.y() - p0.y())
            l2 = math.hypot(p2.x() - p1.x(), p2.y() - p1.y())
            t1 = l1 / max(1e-9, l1 + l2)
            if f <= t1:
                return QPointF(p0.x() + (p1.x() - p0.x()) * (f / t1), p0.y() + (p1.y() - p0.y()) * (f / t1))
            g = (f - t1) / max(1e-9, 1.0 - t1)
            return QPointF(p1.x() + (p2.x() - p1.x()) * g, p1.y() + (p2.y() - p1.y()) * g)
        return self._cell_center((self.sensor_rows - 1) / 2.0, (self.sensor_cols - 1) / 2.0)

    def paintEvent(self, event):  # noqa: N802 - Qt API
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            c = self.colors
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["guide"]))
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 10.0, 10.0)
            rect = self._grid_rect()
            cw, ch = rect.width() / self.sensor_cols, rect.height() / self.sensor_rows
            # cells | ZH: 单元
            for r in range(self.sensor_rows):
                for col in range(self.sensor_cols):
                    cell = QRectF(rect.left() + col * cw + 1.0, rect.top() + r * ch + 1.0,
                                  max(1.0, cw - 2.0), max(1.0, ch - 2.0))
                    fill = QColor("#FFFFFF")
                    if self.mode == "horizontal" and col < self.covered:
                        fill = QColor(c["guideLine"])
                    elif self.mode == "vertical" and r < self.covered:
                        fill = QColor(c["guideLine"])
                    elif self.mode == "replay" and self.replay_points:
                        # trail | ZH: 重放热点的淡化轨迹
                        for k in range(max(0, self.replay_index - 8), self.replay_index + 1):
                            if k < len(self.replay_points) and self.replay_points[k] == (r, col):
                                alpha = 40 + int(120 * (k - max(0, self.replay_index - 8)) / 9.0)
                                fill = QColor(c["dot"])
                                fill.setAlpha(min(255, alpha))
                    p.setPen(QPen(QColor(c["guideLine"]), 1.0))
                    p.setBrush(fill)
                    p.drawRoundedRect(cell, 2.5, 2.5)
            # path | ZH: 引导路径 / 箭头
            if self.mode in ("horizontal", "vertical", "check"):
                pen = QPen(QColor(c["accent"]), 2.4)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                if self.mode == "horizontal":
                    a = self._path_point(0.0)
                    b = self._path_point(1.0)
                    p.drawLine(a, b)
                    self._arrow(p, a, b)
                elif self.mode == "vertical":
                    a = self._path_point(0.0)
                    b = self._path_point(1.0)
                    p.drawLine(a, b)
                    self._arrow(p, a, b)
                else:
                    p0, p1, p2 = self._l_points()
                    p.drawPolyline(QPolygonF([p0, p1, p2]))
                    self._arrow(p, p0, p1)
                    self._arrow(p, p1, p2)
                # start dot | ZH: 起点
                start = self._path_point(0.0)
                p.setPen(QPen(QColor("#FFFFFF"), 2.0))
                p.setBrush(QColor(c["start"]))
                p.drawEllipse(start, 7.0, 7.0)
                # moving highlight | ZH: 移动亮点
                hot = self._path_point(self.progress)
                glow = QColor(c["dot"])
                glow.setAlpha(70)
                p.setPen(Qt.NoPen)
                p.setBrush(glow)
                p.drawEllipse(hot, 13.0, 13.0)
                p.setPen(QPen(QColor("#FFFFFF"), 2.0))
                p.setBrush(QColor(c["dot"]))
                p.drawEllipse(hot, 7.5, 7.5)
            elif self.mode == "replay" and self.replay_points:
                pt = self.replay_points[self.replay_index]
                if pt is not None:
                    hot = self._cell_center(pt[0], pt[1])
                    glow = QColor(c["dot"])
                    glow.setAlpha(70)
                    p.setPen(Qt.NoPen)
                    p.setBrush(glow)
                    p.drawEllipse(hot, min(cw, ch) * 0.75 + 6.0, min(cw, ch) * 0.75 + 6.0)
                    p.setPen(QPen(QColor("#FFFFFF"), 2.0))
                    p.setBrush(QColor(c["dot"]))
                    p.drawEllipse(hot, min(cw, ch) * 0.42 + 3.0, min(cw, ch) * 0.42 + 3.0)
            elif self.mode in ("idle", "baseline"):
                # stationary marker | ZH: 静止/基线标记
                mid = self._cell_center((self.sensor_rows - 1) / 2.0, (self.sensor_cols - 1) / 2.0)
                p.setPen(QPen(QColor(c["guideLine"]), 2.0))
                p.setBrush(QColor("#FFFFFF"))
                p.drawEllipse(mid, 10.0, 10.0)
                p.setPen(QPen(QColor(c["accent"]), 2.0))
                p.drawEllipse(mid, 5.0, 5.0)
        finally:
            p.end()

    def _arrow(self, p: QPainter, a: QPointF, b: QPointF):
        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return
        ux, uy = dx / length, dy / length
        size = 8.0
        tip = QPointF(b.x() - ux * 8.0, b.y() - uy * 8.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colors["accent"]))
        p.drawPolygon(QPolygonF([tip, QPointF(tip.x() - ux * size - uy * size * 0.55, tip.y() - uy * size + ux * size * 0.55),
                                 QPointF(tip.x() - ux * size + uy * size * 0.55, tip.y() - uy * size - ux * size * 0.55)]))


# ---------------------------------------------------------------------------
# Channel chips | ZH: 板端通道状态条（突出漏检/待复核/多余/未接）
# ---------------------------------------------------------------------------
class ChannelChipGrid(QWidget):
    """ZH: 通道状态色块：已确认/待复核/漏检/多余/未接/未确认未接一眼可见；仅状态展示。
    EN: Channel status chips: confirmed / review / missing / extra / unused / unconfirmed-unused at a glance."""

    def __init__(self, parent=None, *, columns: int = 6, colors: Optional[Mapping] = None):
        super().__init__(parent)
        self.colors = dict(COLORS if colors is None else colors)
        self.columns = max(1, int(columns))
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(4)
        self.grid.setVerticalSpacing(4)
        self.chips: list = []
        self.items: list = []

    def set_items(self, items: Sequence[Mapping]):
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.deleteLater()
        self.chips = []
        self.items = [dict(it) for it in items]
        c = self.colors
        styles = {
            "confirmed": (c["okBg"], c["ok"]), "review": (c["warnBg"], c["warn"]),
            "missing": (c["errorBg"], c["error"]), "extra": (c["errorBg"], c["error"]),
            "unused": ("#EEF0F3", c["muted"]), "unresolved": (c["warnBg"], c["warn"]),
            "unconfirmed": (c["warnBg"], c["warn"]),
        }
        for i, it in enumerate(self.items):
            lab = QLabel(str(it.get("text", "")))
            lab.setAlignment(Qt.AlignCenter)
            lab.setMinimumHeight(22)
            bg, fg = styles.get(str(it.get("kind", "confirmed")), styles["confirmed"])
            border = "dashed" if str(it.get("kind", "")) == "unconfirmed" else "solid"
            lab.setStyleSheet(f"QLabel{{background:{bg};color:{fg};border:1px {border} {fg};border-radius:5px;padding:2px 5px;font-weight:600;}}")
            if it.get("tooltip"):
                lab.setToolTip(str(it["tooltip"]))
            self.grid.addWidget(lab, i // self.columns, i % self.columns)
            self.chips.append(lab)
        self.updateGeometry()

    def kinds(self) -> list:
        return [str(it.get("kind", "")) for it in self.items]

    def texts(self) -> list:
        return [str(it.get("text", "")) for it in self.items]


# ---------------------------------------------------------------------------
# Manual mapping dialog | ZH: 手工补齐/修正后重做核对
# ---------------------------------------------------------------------------
class ManualMappingDialog(QDialog):
    """ZH: 手工补齐/修正映射（支持小阵列 x/“unused”）；确认后仍需重新做 L 形核对才可应用。
    EN: Manual mapping fix (supports small arrays via x/"unused"); a new L-path check is still required before apply."""

    def __init__(self, candidate: Optional[WiringCandidate], *, board_rows: int, board_cols: int,
                 sensor_rows: int, sensor_cols: int, previous_mapping: Optional[dict] = None,
                 colors: Optional[Mapping] = None, parent=None):
        super().__init__(parent)
        self.colors = dict(COLORS if colors is None else colors)
        self.board_rows, self.board_cols = int(board_rows), int(board_cols)
        self.sensor_rows, self.sensor_cols = int(sensor_rows), int(sensor_cols)
        self.previous_mapping = previous_mapping
        self.candidate: Optional[WiringCandidate] = None
        self.setWindowTitle(_tr("ui.gesture.manual.title"))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        info = QLabel(_tr("ui.gesture.manual.hint", rows=self.board_rows, cols=self.board_cols))
        info.setWordWrap(True)
        lay.addWidget(info)
        self.swap_cb = QCheckBox(_tr("ui.gesture.manual.axis_swap"))
        self.swap_cb.setChecked(bool(candidate.axis_swap) if candidate is not None else False)
        lay.addWidget(self.swap_cb)
        grid = QGridLayout()
        grid.addWidget(QLabel(_tr("ui.gesture.manual.rows_label", dim=self.board_rows)), 0, 0)
        self.rows_edit = QLineEdit()
        self.rows_edit.setPlaceholderText("R1,R2,...,Rx")
        grid.addWidget(self.rows_edit, 0, 1)
        grid.addWidget(QLabel(_tr("ui.gesture.manual.cols_label", dim=self.board_cols)), 1, 0)
        self.cols_edit = QLineEdit()
        self.cols_edit.setPlaceholderText("C1,C2,...,Cx")
        grid.addWidget(self.cols_edit, 1, 1)
        lay.addLayout(grid)
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:%s;" % self.colors["warn"])
        lay.addWidget(self.hint)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.ok_btn = QPushButton(_tr("ui.gesture.manual.ok"))
        self.cancel_btn = QPushButton(_tr("ui.gesture.common.cancel"))
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.ok_btn)
        lay.addLayout(btns)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._accept)
        self._prefill(candidate)

    def _prefill(self, candidate: Optional[WiringCandidate]):
        if candidate is not None and candidate.row_to_sensor:
            rvals = candidate.row_to_sensor
            cvals = candidate.col_to_sensor
        else:
            rvals = tuple(None for _ in range(self.board_rows))
            cvals = tuple(None for _ in range(self.board_cols))
        def txt(vals):
            return ",".join("x" if v is None else str(int(v)) for v in vals)
        self.rows_edit.setText(txt(rvals))
        self.cols_edit.setText(txt(cvals))

    @staticmethod
    def _parse(text: str):
        out = []
        for part in str(text or "").replace("，", ",").replace(" ", ",").split(","):
            part = part.strip()
            if not part:
                continue
            if part.lower() in ("x", "-", "none", "unused"):
                out.append(None)
            else:
                out.append(int(part))
        return out

    def _accept(self):
        try:
            doc = {"board_rows": self.board_rows, "board_cols": self.board_cols,
                   "sensor_rows": self.sensor_rows, "sensor_cols": self.sensor_cols,
                   "row_to_sensor": self._parse(self.rows_edit.text()),
                   "col_to_sensor": self._parse(self.cols_edit.text()),
                   "axis_swap": bool(self.swap_cb.isChecked()),
                   "axis_swap_confirmed": bool(self.swap_cb.isChecked()),
                   "unused_confirmed": True}
            self.candidate = candidate_from_mapping_dict(doc, previous_mapping=self.previous_mapping)
        except Exception as exc:
            self.hint.setText(_tr("ui.gesture.manual.invalid", detail=str(exc)))
            return
        self.accept()


# ---------------------------------------------------------------------------
# Wizard panel | ZH: 可嵌入向导面板（核心状态机 + 视图）
# ---------------------------------------------------------------------------
class GestureWizardPanel(QWidget):
    """ZH: 可嵌入的划线识别向导：摆正→基线→横划→竖划→独立 L 形核对→确认应用。
    只通过 GestureHost 启动/停止自己拥有的临时会话；不建记录、不改其它板、不覆盖原接线。
    EN: Embeddable swipe wiring wizard: align -> baseline -> horizontal -> vertical -> independent
    L-path check -> confirm/apply.  It starts/stops only the temporary session it owns through the
    GestureHost; it never records, never touches other boards and never overwrites the existing wiring."""

    state_changed = Signal(str)
    candidate_changed = Signal()
    applied = Signal(dict)
    cancelled = Signal()
    finished = Signal(dict)
    manual_requested = Signal(dict)

    TICK_MS = 80
    REPLAY_SPEED = 1.0

    def __init__(self, host: Optional[GestureHost] = None, *, board_key: str = "", board_label: str = "",
                 board_rows: int = 12, board_cols: int = 12, source: str = "", rate_hz: float = 100.0,
                 config: Optional[GestureConfig] = None, colors: Optional[Mapping] = None,
                 previous_mapping: Optional[dict] = None,
                 target_rows: Optional[int] = None, target_cols: Optional[int] = None,
                 known_rows=None, known_cols=None, active_mode: Optional[str] = None,
                 parent=None):
        super().__init__(parent)
        self.host = host if host is not None else GestureHost()
        self.colors = dict(COLORS if colors is None else colors)
        self.cfg = config or GestureConfig()
        self._fallback = {"board_key": board_key, "label": board_label, "rows": int(board_rows),
                          "cols": int(board_cols), "source": source, "rate_hz": float(rate_hz or 0.0)}
        self.previous_mapping = previous_mapping
        self.snap: dict = {}
        self.board_key = str(board_key or "")
        self.board_rows = int(board_rows or 12)
        self.board_cols = int(board_cols or 12)
        self.source = str(source or "")
        self.board_label = str(board_label or board_key or "L1")
        self.state = STATE_SETUP
        self.policy: Optional[ConnectionPolicy] = None
        self.target_rows = int(board_rows or 12)
        self.target_cols = int(board_cols or 12)
        self.recognizer = None
        self.rec = None
        self.candidate: Optional[WiringCandidate] = None
        self.axis_results: dict = {}
        self.axis_runs: dict = {"horizontal": [], "vertical": []}
        self.last_runs: dict = {}
        self.check_result = None
        self.baseline_report: Optional[dict] = None
        self.owns_session = False
        self.owned_sid: Optional[int] = None
        self.binding: Optional[dict] = None
        self.binding_rate: float = 0.0
        self._listening = False
        self._stopping_owned = False
        self._pending_abort: Optional[str] = None
        self._axis_swap_confirmed = False
        self._unused_confirmed = False
        self._last_message = ""
        self._last_level = "info"
        self._replaying = False
        self._replay = {}
        self._target_seconds: Optional[int] = None
        self._order_plain = {"board": "", "recognized": ""}
        self._last_applied: dict = {}
        self._last_stop: dict = {}
        # P1: explicit small-array target + known channel sets (host snapshot / constructor); applied after the
        # initial host snapshot so host INFO rows=12 never overrides a 9x9 target.
        # ZH: P1：小阵列目标尺寸与已知通道集合在应用宿主初始快照之后设置，避免被宿主 INFO 12×12 覆盖。
        self._target_request = {"target_rows": target_rows, "target_cols": target_cols,
                                "known_rows": known_rows, "known_cols": known_cols, "active_mode": active_mode}
        self._target_config: dict = {}
        self._target_error = ""
        self._build_ui()
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(self.TICK_MS)
        self._tick_timer.timeout.connect(self._on_tick)
        self._replay_timer = QTimer(self)
        self._replay_timer.setInterval(40)
        self._replay_timer.timeout.connect(self._replay_tick)
        self._apply_snapshot(self._host_snapshot(), initial=True)
        self._apply_initial_target()
        self._refresh_all()

    # ------------------------------------------------------------------ UI build
    def _build_ui(self):
        c = self.colors
        self.setObjectName("gestureWizardPanel")
        self.setStyleSheet(
            "QWidget#gestureWizardPanel{background:%s;color:%s;}"
            "QFrame#gestureCard{background:%s;border:1px solid %s;border-radius:8px;}"
            "QLabel#gestureTitle{font-weight:700;}"
            "QLabel#gestureCardTitle{font-weight:700;color:%s;}"
            "QLabel#gestureHint{color:%s;}"
            "QLabel#gesturePrompt{font-weight:600;}"
            "QLabel#gestureMsg{color:%s;}"
            "QPushButton#gesturePrimary{background:%s;color:%s;border:1px solid %s;border-radius:6px;padding:5px 12px;font-weight:600;}"
            "QPushButton#gesturePrimary:disabled{background:%s;color:%s;border-color:%s;}"
            "QPushButton{border:1px solid %s;border-radius:6px;padding:4px 10px;background:%s;color:%s;}"
            "QPushButton:disabled{color:%s;background:%s;}"
            "QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox{border:1px solid %s;border-radius:5px;padding:2px 5px;background:%s;color:%s;}"
            % (c["bg"], c["text"], c["panel"], c["border"], c["text"], c["weak"], c["weak"],
               c["accent"], c["onAccent"], c["accent"], "#D7DCE2", c["muted"], c["border"],
               c["border"], c["panel"], c["text"], c["muted"], c["panelAlt"], c["border"], c["panel"], c["text"])
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)
        # Header | ZH: 顶部：常驻当前板名、来源、有效帧率、返回/取消
        header = QHBoxLayout()
        header.setSpacing(8)
        self.title_label = QLabel(_tr("ui.gesture.title"))
        self.title_label.setObjectName("gestureTitle")
        header.addWidget(self.title_label)
        self.board_info_label = QLabel("")
        self.board_info_label.setObjectName("gestureHint")
        self.board_info_label.setWordWrap(True)
        header.addWidget(self.board_info_label, 1)
        self.back_btn = QPushButton(_tr("ui.gesture.common.back"))
        self.back_btn.setObjectName("gestureBack")
        header.addWidget(self.back_btn)
        root.addLayout(header)
        # Stepper | ZH: 步骤条
        self.step_labels: list = []
        step_row = QHBoxLayout()
        step_row.setSpacing(4)
        for i in range(6):
            lab = QLabel("")
            lab.setAlignment(Qt.AlignCenter)
            lab.setMinimumHeight(24)
            self.step_labels.append(lab)
            step_row.addWidget(lab, 1)
        root.addLayout(step_row)
        # Scroll body | ZH: 窄窗可滚动主体
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("gestureBody")
        self.body_layout = QVBoxLayout(body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(8)
        # ---- Setup card | ZH: 识别前设置
        self.setup_card = QFrame()
        self.setup_card.setObjectName("gestureCard")
        sl = QVBoxLayout(self.setup_card)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(6)
        self.setup_title = QLabel(_tr("ui.gesture.setup.title"))
        self.setup_title.setObjectName("gestureCardTitle")
        sl.addWidget(self.setup_title)
        self.setup_intro = QLabel(_tr("ui.gesture.setup.intro"))
        self.setup_intro.setObjectName("gestureHint")
        self.setup_intro.setWordWrap(True)
        sl.addWidget(self.setup_intro)
        target_row = QHBoxLayout()
        target_row.setSpacing(6)
        self.small_cb = QCheckBox(_tr("ui.gesture.setup.small_array"))
        self.small_cb.setObjectName("gestureSmallCheck")
        target_row.addWidget(self.small_cb)
        self.target_rows_spin = QSpinBox()
        self.target_rows_spin.setRange(1, 32)
        self.target_rows_spin.setValue(self.target_rows)
        self.target_rows_spin.setObjectName("gestureTargetRows")
        self.target_cols_spin = QSpinBox()
        self.target_cols_spin.setRange(1, 32)
        self.target_cols_spin.setValue(self.target_cols)
        self.target_cols_spin.setObjectName("gestureTargetCols")
        target_row.addWidget(QLabel(_tr("ui.gesture.setup.sensor_rows")))
        target_row.addWidget(self.target_rows_spin)
        target_row.addWidget(QLabel("×"))
        target_row.addWidget(QLabel(_tr("ui.gesture.setup.sensor_cols")))
        target_row.addWidget(self.target_cols_spin)
        target_row.addStretch(1)
        sl.addLayout(target_row)
        self.board_size_hint = QLabel("")
        self.board_size_hint.setObjectName("gestureHint")
        self.board_size_hint.setWordWrap(True)
        sl.addWidget(self.board_size_hint)
        active_row = QHBoxLayout()
        active_row.setSpacing(6)
        active_row.addWidget(QLabel(_tr("ui.gesture.setup.active_mode")))
        self.active_combo = QComboBox()
        self.active_combo.addItem(_tr("ui.gesture.setup.active_known"), "known")
        self.active_combo.addItem(_tr("ui.gesture.setup.active_unknown"), "unknown")
        self.active_combo.setObjectName("gestureActiveMode")
        active_row.addWidget(self.active_combo)
        self.prefix_btn = QPushButton(_tr("ui.gesture.setup.prefix"))
        self.prefix_btn.setObjectName("gesturePrefix")
        active_row.addWidget(self.prefix_btn)
        active_row.addStretch(1)
        sl.addLayout(active_row)
        conn_row = QHBoxLayout()
        conn_row.setSpacing(6)
        self.rows_label = QLabel(_tr("ui.gesture.setup.connected_rows", dim=self.board_rows))
        conn_row.addWidget(self.rows_label)
        self.rows_edit = QLineEdit()
        self.rows_edit.setObjectName("gestureConnectedRows")
        self.rows_edit.setPlaceholderText("1-12")
        self.rows_edit.setClearButtonEnabled(True)
        conn_row.addWidget(self.rows_edit, 1)
        sl.addLayout(conn_row)
        conn_row2 = QHBoxLayout()
        conn_row2.setSpacing(6)
        self.cols_label = QLabel(_tr("ui.gesture.setup.connected_cols", dim=self.board_cols))
        conn_row2.addWidget(self.cols_label)
        self.cols_edit = QLineEdit()
        self.cols_edit.setObjectName("gestureConnectedCols")
        self.cols_edit.setPlaceholderText("1-12")
        self.cols_edit.setClearButtonEnabled(True)
        conn_row2.addWidget(self.cols_edit, 1)
        sl.addLayout(conn_row2)
        self.set_hint = QLabel("")
        self.set_hint.setObjectName("gestureHint")
        self.set_hint.setWordWrap(True)
        sl.addWidget(self.set_hint)
        rate_row = QHBoxLayout()
        rate_row.setSpacing(6)
        rate_row.addWidget(QLabel(_tr("ui.gesture.setup.rate")))
        self.rate_spin = QDoubleSpinBox()
        self.rate_spin.setRange(0.1, 520.833)
        self.rate_spin.setDecimals(3)
        self.rate_spin.setSuffix(" Hz")
        self.rate_spin.setValue(100.0)
        self.rate_spin.setObjectName("gestureRate")
        rate_row.addWidget(self.rate_spin)
        self.rec_rate_btn = QPushButton("")
        self.rec_rate_btn.setObjectName("gestureRecommendedRate")
        rate_row.addWidget(self.rec_rate_btn)
        self.rate_hint = QLabel("")
        self.rate_hint.setObjectName("gestureHint")
        self.rate_hint.setWordWrap(True)
        rate_row.addWidget(self.rate_hint, 1)
        sl.addLayout(rate_row)
        start_row = QHBoxLayout()
        start_row.setSpacing(6)
        self.start_btn = QPushButton(_tr("ui.gesture.setup.start"))
        self.start_btn.setObjectName("gestureStart")
        self.start_btn.setProperty("primary", True)
        start_row.addWidget(self.start_btn)
        self.reuse_btn = QPushButton(_tr("ui.gesture.setup.reuse"))
        self.reuse_btn.setObjectName("gestureReuse")
        start_row.addWidget(self.reuse_btn)
        self.restart_baseline_btn = QPushButton(_tr("ui.gesture.setup.restart_baseline"))
        self.restart_baseline_btn.setObjectName("gestureRestartBaseline")
        start_row.addWidget(self.restart_baseline_btn)
        start_row.addStretch(1)
        sl.addLayout(start_row)
        self.setup_msg = QLabel("")
        self.setup_msg.setObjectName("gestureHint")
        self.setup_msg.setWordWrap(True)
        sl.addWidget(self.setup_msg)
        self.body_layout.addWidget(self.setup_card)
        # ---- Prompt/guide card | ZH: 主提示 + 阵列示意 + 实时状态
        self.prompt_card = QFrame()
        self.prompt_card.setObjectName("gestureCard")
        pl = QVBoxLayout(self.prompt_card)
        pl.setContentsMargins(10, 8, 10, 8)
        pl.setSpacing(6)
        self.prompt_label = QLabel(_tr("ui.gesture.prompt.setup"))
        self.prompt_label.setObjectName("gesturePrompt")
        self.prompt_label.setWordWrap(True)
        pl.addWidget(self.prompt_label)
        self.guide = GestureGuideWidget(colors=self.colors)
        self.guide.setObjectName("gestureGuide")
        self.guide.setMinimumHeight(200)
        pl.addWidget(self.guide, 1)
        self.live_label = QLabel("")
        self.live_label.setObjectName("gestureLive")
        self.live_label.setWordWrap(True)
        pl.addWidget(self.live_label)
        self.warn_label = QLabel("")
        self.warn_label.setObjectName("gestureWarn")
        self.warn_label.setWordWrap(True)
        pl.addWidget(self.warn_label)
        self.body_layout.addWidget(self.prompt_card)
        # ---- Result card | ZH: 结果预览（板端顺序/识别后、通道高亮、核对、确认）
        self.result_card = QFrame()
        self.result_card.setObjectName("gestureCard")
        rl = QVBoxLayout(self.result_card)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(6)
        self.result_title = QLabel(_tr("ui.gesture.result.title"))
        self.result_title.setObjectName("gestureCardTitle")
        rl.addWidget(self.result_title)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("gestureResultSummary")
        self.summary_label.setWordWrap(True)
        rl.addWidget(self.summary_label)
        order_row = QHBoxLayout()
        order_row.setSpacing(8)
        left = QFrame()
        left.setObjectName("gestureCard")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(8, 6, 8, 6)
        self.order_board_title = QLabel(_tr("ui.gesture.result.board_order"))
        self.order_board_title.setObjectName("gestureCardTitle")
        ll.addWidget(self.order_board_title)
        self.order_board_label = QLabel("")
        self.order_board_label.setObjectName("gestureBoardOrder")
        self.order_board_label.setWordWrap(True)
        self.order_board_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ll.addWidget(self.order_board_label)
        order_row.addWidget(left, 1)
        right = QFrame()
        right.setObjectName("gestureCard")
        rr = QVBoxLayout(right)
        rr.setContentsMargins(8, 6, 8, 6)
        self.order_recog_title = QLabel(_tr("ui.gesture.result.recognized_order"))
        self.order_recog_title.setObjectName("gestureCardTitle")
        rr.addWidget(self.order_recog_title)
        self.order_recog_label = QLabel("")
        self.order_recog_label.setObjectName("gestureRecognizedOrder")
        self.order_recog_label.setWordWrap(True)
        self.order_recog_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rr.addWidget(self.order_recog_label)
        order_row.addWidget(right, 1)
        self.order_row_widget = QWidget()
        self.order_row_widget.setLayout(order_row)
        rl.addWidget(self.order_row_widget)
        self.row_strip_title = QLabel(_tr("ui.gesture.result.row_strip"))
        self.row_strip_title.setObjectName("gestureHint")
        rl.addWidget(self.row_strip_title)
        self.row_strip = ChannelChipGrid(columns=6, colors=self.colors)
        self.row_strip.setObjectName("gestureRowStrip")
        rl.addWidget(self.row_strip)
        self.col_strip_title = QLabel(_tr("ui.gesture.result.col_strip"))
        self.col_strip_title.setObjectName("gestureHint")
        rl.addWidget(self.col_strip_title)
        self.col_strip = ChannelChipGrid(columns=6, colors=self.colors)
        self.col_strip.setObjectName("gestureColStrip")
        rl.addWidget(self.col_strip)
        self.review_label = QLabel("")
        self.review_label.setObjectName("gestureReview")
        self.review_label.setWordWrap(True)
        rl.addWidget(self.review_label)
        self.unused_label = QLabel("")
        self.unused_label.setObjectName("gestureUnused")
        self.unused_label.setWordWrap(True)
        rl.addWidget(self.unused_label)
        self.axis_swap_label = QLabel("")
        self.axis_swap_label.setObjectName("gestureAxisSwap")
        self.axis_swap_label.setWordWrap(True)
        rl.addWidget(self.axis_swap_label)
        self.check_label = QLabel("")
        self.check_label.setObjectName("gestureCheck")
        self.check_label.setWordWrap(True)
        rl.addWidget(self.check_label)
        self.check_detail_label = QLabel("")
        self.check_detail_label.setObjectName("gestureCheckDetail")
        self.check_detail_label.setWordWrap(True)
        rl.addWidget(self.check_detail_label)
        self.alt_label = QLabel("")
        self.alt_label.setObjectName("gestureAlternatives")
        self.alt_label.setWordWrap(True)
        rl.addWidget(self.alt_label)
        confirm_row = QHBoxLayout()
        confirm_row.setSpacing(6)
        self.confirm_swap_btn = QPushButton(_tr("ui.gesture.result.confirm_swap"))
        self.confirm_swap_btn.setObjectName("gestureConfirmSwap")
        confirm_row.addWidget(self.confirm_swap_btn)
        self.confirm_unused_btn = QPushButton(_tr("ui.gesture.result.confirm_unused"))
        self.confirm_unused_btn.setObjectName("gestureConfirmUnused")
        confirm_row.addWidget(self.confirm_unused_btn)
        confirm_row.addStretch(1)
        rl.addLayout(confirm_row)
        self.body_layout.addWidget(self.result_card)
        self.body_layout.addStretch(1)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)
        # ---- Bottom bar | ZH: 底部固定操作区（窄窗仍可见取消/应用）
        self.msg_label = QLabel("")
        self.msg_label.setObjectName("gestureMsg")
        self.msg_label.setWordWrap(True)
        root.addWidget(self.msg_label)
        self.bottom_host = QWidget()
        # ZH: 底部动作按钮按可用宽度自动换行（520×360 窄窗仍可见取消/应用）。
        # EN: Bottom action buttons wrap by available width (cancel/apply stay reachable at 520x360).
        FlowLayout = None
        try:
            from .wiring_editor import FlowLayout as _FlowLayout
            FlowLayout = _FlowLayout
        except Exception:
            FlowLayout = None
        if FlowLayout is not None:
            self.bottom_layout = FlowLayout(self.bottom_host, margin=0, spacing=5)
        else:
            self.bottom_layout = QHBoxLayout(self.bottom_host)
            self.bottom_layout.setContentsMargins(0, 0, 0, 0)
            self.bottom_layout.setSpacing(5)
        self.retry_h_btn = QPushButton(_tr("ui.gesture.action.retry_h"))
        self.retry_h_btn.setObjectName("gestureRetryH")
        self.reverse_cb = QCheckBox(_tr("ui.gesture.action.reverse"))
        self.reverse_cb.setObjectName("gestureReverseRetry")
        self.retry_v_btn = QPushButton(_tr("ui.gesture.action.retry_v"))
        self.retry_v_btn.setObjectName("gestureRetryV")
        self.redo_check_btn = QPushButton(_tr("ui.gesture.action.redo_check"))
        self.redo_check_btn.setObjectName("gestureRedoCheck")
        self.replay_combo = QComboBox()
        self.replay_combo.addItem(_tr("ui.gesture.action.replay_h"), "horizontal")
        self.replay_combo.addItem(_tr("ui.gesture.action.replay_v"), "vertical")
        self.replay_combo.addItem(_tr("ui.gesture.action.replay_check"), "check")
        self.replay_combo.setObjectName("gestureReplaySelect")
        self.replay_btn = QPushButton(_tr("ui.gesture.action.replay"))
        self.replay_btn.setObjectName("gestureReplay")
        self.manual_btn = QPushButton(_tr("ui.gesture.action.manual"))
        self.manual_btn.setObjectName("gestureManual")
        self.save_preset_btn = QPushButton(_tr("ui.gesture.action.save_preset"))
        self.save_preset_btn.setObjectName("gestureSavePreset")
        self.apply_btn = QPushButton(_tr("ui.gesture.action.apply"))
        self.apply_btn.setObjectName("gestureApply")
        self.cancel_btn = QPushButton(_tr("ui.gesture.common.cancel"))
        self.cancel_btn.setObjectName("gestureCancel")
        for w in (self.retry_h_btn, self.reverse_cb, self.retry_v_btn, self.redo_check_btn,
                  self.replay_combo, self.replay_btn, self.manual_btn, self.save_preset_btn,
                  self.apply_btn, self.cancel_btn):
            self.bottom_layout.addWidget(w)
        if hasattr(self.bottom_layout, "addStretch"):
            self.bottom_layout.addStretch(1)
        root.addWidget(self.bottom_host)
        # connections | ZH: 信号连接
        self.back_btn.clicked.connect(self.cancel)
        self.cancel_btn.clicked.connect(self.cancel)
        self.small_cb.toggled.connect(self._on_setup_changed)
        self.target_rows_spin.valueChanged.connect(self._on_setup_changed)
        self.target_cols_spin.valueChanged.connect(self._on_setup_changed)
        self.active_combo.currentIndexChanged.connect(self._on_setup_changed)
        self.rows_edit.textChanged.connect(self._on_setup_changed)
        self.cols_edit.textChanged.connect(self._on_setup_changed)
        self.prefix_btn.clicked.connect(self._fill_prefix)
        self.rec_rate_btn.clicked.connect(self._use_recommended_rate)
        self.start_btn.clicked.connect(lambda: self.start())
        self.reuse_btn.clicked.connect(lambda: self.start(reuse=True))
        self.restart_baseline_btn.clicked.connect(self.restart_baseline)
        self.retry_h_btn.clicked.connect(lambda: self.retry_axis("horizontal", reverse=bool(self.reverse_cb.isChecked())))
        self.retry_v_btn.clicked.connect(lambda: self.retry_axis("vertical", reverse=bool(self.reverse_cb.isChecked())))
        self.redo_check_btn.clicked.connect(self.redo_check)
        self.replay_btn.clicked.connect(lambda: self.start_replay(self.replay_combo.currentData()))
        self.manual_btn.clicked.connect(self.open_manual_dialog)
        self.save_preset_btn.clicked.connect(lambda: self.save_preset())
        self.apply_btn.clicked.connect(self.apply)
        self.confirm_swap_btn.clicked.connect(lambda: self.confirm_axis_swap(True))
        self.confirm_unused_btn.clicked.connect(lambda: self.confirm_unused(True))
        self._on_setup_changed()

    # ------------------------------------------------------------------ snapshot / header
    def _host_snapshot(self) -> dict:
        try:
            snap = self.host.snapshot()
            return dict(snap) if isinstance(snap, dict) else {}
        except Exception:
            return {}

    def _apply_snapshot(self, snap: dict, *, initial: bool = False) -> dict:
        merged = {**self._fallback, **({} if not snap else snap)}
        if not merged.get("available", True) and not snap:
            merged.update({"rows": self._fallback["rows"], "cols": self._fallback["cols"],
                           "board_key": self._fallback["board_key"], "label": self._fallback["label"]})
        if not merged.get("rows"):
            merged["rows"] = self.board_rows
        if not merged.get("cols"):
            merged["cols"] = self.board_cols
        self.snap = merged
        if initial:
            # ZH: 初始帧率输入采用宿主推荐值（12×12→100 Hz，32×32→10 Hz），用户仍可显式修改。
            # EN: Initial rate input follows the host recommendation (12x12 -> 100 Hz, 32x32 -> 10 Hz);
            # the user can still change it explicitly.
            rec0 = merged.get("recommended_rate_hz")
            if rec0:
                try:
                    self.rate_spin.blockSignals(True)
                    self.rate_spin.setValue(float(rec0))
                    self.rate_spin.blockSignals(False)
                except Exception:
                    pass
        if initial or self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED):
            if int(merged.get("rows") or 0) > 0 and int(merged.get("cols") or 0) > 0 and not self.binding:
                self.board_rows = int(merged["rows"])
                self.board_cols = int(merged["cols"])
            self.board_key = str(merged.get("board_key") or self.board_key)
            self.board_label = str(merged.get("label") or self.board_label)
            self.source = str(merged.get("source") or self.source)
        return merged

    def _refresh_header(self):
        snap = self.snap
        rate = snap.get("rate_hz") or 0.0
        src = str(snap.get("source") or self.source or "")
        src_txt = (_tr("ui.gesture.source.sim") if src == "sim" else
                   _tr("ui.gesture.source.real") if src else _tr("ui.gesture.source.unknown"))
        rate_txt = _fmt_rate(rate) if rate else "—"
        est = self.recognizer.rate_estimate() if self.recognizer is not None else 0.0
        if est and (self.state in (STATE_BASELINE, STATE_SWIPE_H, STATE_SWIPE_V, STATE_CHECK)):
            rate_txt = _fmt_rate(est)
        parts = [_tr("ui.gesture.header.board", label=self.board_label),
                 _tr("ui.gesture.header.source", source=src_txt),
                 _tr("ui.gesture.header.size", rows=self.board_rows, cols=self.board_cols),
                 _tr("ui.gesture.header.rate", rate=rate_txt)]
        if self.state not in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED):
            tgt = self.policy.target_rows if self.policy is not None and self.policy.target_rows else self.target_rows
            tgc = self.policy.target_cols if self.policy is not None and self.policy.target_cols else self.target_cols
            parts.append(_tr("ui.gesture.header.sensor", rows=tgt or self.target_rows, cols=tgc or self.target_cols))
        self.board_info_label.setText(" · ".join(parts))
        self.title_label.setText(_tr("ui.gesture.title"))

    # ------------------------------------------------------------------ setup helpers
    def _on_setup_changed(self, *args):
        if self.state not in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED):
            return
        self._target_error = ""
        if self.sender() is self.small_cb and self.small_cb.isChecked():
            # ZH: 首次打开小阵列时给一个合理默认（板端-3，如 12→9），用户仍可显式修改。
            # EN: First enabling the small array suggests board-3 (12 -> 9); the user can still edit it.
            if self.target_rows_spin.value() == self.board_rows and self.target_cols_spin.value() == self.board_cols:
                self.target_rows_spin.setValue(max(1, self.board_rows - 3))
                self.target_cols_spin.setValue(max(1, self.board_cols - 3))
        self._update_setup_hints()

    def _update_setup_hints(self):
        small = bool(self.small_cb.isChecked())
        for w in (self.target_rows_spin, self.target_cols_spin):
            w.setEnabled(small and self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED))
        self.active_combo.setEnabled(small and self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED))
        known = small and str(self.active_combo.currentData() or "known") == "known"
        for w in (self.rows_edit, self.cols_edit, self.prefix_btn):
            w.setEnabled(known and self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED))
        if not small:
            self.target_rows_spin.blockSignals(True)
            self.target_cols_spin.blockSignals(True)
            self.target_rows_spin.setValue(max(1, min(32, self.board_rows)))
            self.target_cols_spin.setValue(max(1, min(32, self.board_cols)))
            self.target_rows_spin.blockSignals(False)
            self.target_cols_spin.blockSignals(False)
            self.board_size_hint.setText(_tr("ui.gesture.setup.full_board_hint", rows=self.board_rows, cols=self.board_cols))
            self.set_hint.setText(_tr("ui.gesture.setup.full_board_used", rows=self.board_rows, cols=self.board_cols))
            self.setup_msg.setText("")
        else:
            tr, tc = int(self.target_rows_spin.value()), int(self.target_cols_spin.value())
            self.board_size_hint.setText(_tr("ui.gesture.setup.small_board_hint", rows=self.board_rows, cols=self.board_cols, target_rows=tr, target_cols=tc))
            if known:
                try:
                    cr = parse_channel_list(self.rows_edit.text(), self.board_rows)
                    cc = parse_channel_list(self.cols_edit.text(), self.board_cols)
                    ur = unused_of(cr, self.board_rows)
                    uc = unused_of(cc, self.board_cols)
                    remaining = max(0, self.board_rows - len(cr)) + max(0, self.board_cols - len(cc))
                    self.set_hint.setText(_tr("ui.gesture.setup.set_summary", rows=len(cr), target_rows=tr, cols=len(cc), target_cols=tc, board_rows=self.board_rows, board_cols=self.board_cols, remaining=remaining, unused_rows=format_channel_list(ur, "R"), unused_cols=format_channel_list(uc, "C")))
                except Exception as exc:
                    self.set_hint.setText(str(exc))
            else:
                self.set_hint.setText(_tr("ui.gesture.setup.unknown_hint", target_rows=tr, target_cols=tc))
        rec = self.snap.get("recommended_rate_hz")
        if rec is None:
            rec = self._fallback.get("rate_hz") or 100.0
        self.rec_rate_btn.setText(_tr("ui.gesture.setup.use_recommended", rate=_fmt_rate(rec)))
        self.rate_spin.setEnabled(self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED))
        self.rate_hint.setText(_tr("ui.gesture.setup.rate_hint", rate=_fmt_rate(rec)))
        # start / reuse availability | ZH: 开始/复用可用性
        snap = self.snap
        idle = (self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED) and not self._listening)
        locked = str(snap.get("locked_reason") or "")
        busy = bool(snap.get("session_active")) or str(snap.get("state") or "idle") not in ("idle",)
        can_reuse = bool(snap.get("can_reuse"))
        self.start_btn.setEnabled(idle and not busy and not locked)
        self.reuse_btn.setEnabled(idle and can_reuse and not locked)
        self.reuse_btn.setVisible(bool(can_reuse) or busy)
        self.rows_label.setText(_tr("ui.gesture.setup.connected_rows", dim=self.board_rows))
        self.cols_label.setText(_tr("ui.gesture.setup.connected_cols", dim=self.board_cols))
        self.start_btn.setProperty("primary", True)
        self.start_btn.setStyleSheet("")
        self.apply_btn.setProperty("primary", True)
        if locked:
            self.setup_msg.setText(_tr("ui.gesture.setup.locked", reason=locked))
        elif busy and not can_reuse:
            self.setup_msg.setText(_tr("ui.gesture.setup.busy", state=str(snap.get("state") or "")))
        elif can_reuse and self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED):
            self.setup_msg.setText(_tr("ui.gesture.setup.can_reuse"))
        elif self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED):
            self.setup_msg.setText("")
        if self._target_error and self.state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED):
            self.setup_msg.setText(self._target_error)

    def _fill_prefix(self):
        try:
            tr, tc = int(self.target_rows_spin.value()), int(self.target_cols_spin.value())
            self.rows_edit.setText(",".join(str(i) for i in range(1, tr + 1)))
            self.cols_edit.setText(",".join(str(i) for i in range(1, tc + 1)))
        except Exception:
            pass

    def _use_recommended_rate(self):
        rec = self.snap.get("recommended_rate_hz")
        if rec is None:
            rec = self._fallback.get("rate_hz") or 100.0
        try:
            self.rate_spin.setValue(float(rec))
        except Exception:
            pass
        self._message(_tr("ui.gesture.info.recommended_rate", rate=_fmt_rate(rec)), "info")

    def _resolve_target(self) -> dict:
        br, bc = self.board_rows, self.board_cols
        if not self.small_cb.isChecked():
            return {"rows": br, "cols": bc, "known": True,
                    "connected_rows": tuple(range(1, br + 1)), "connected_cols": tuple(range(1, bc + 1)),
                    "policy": build_connection_policy(br, bc, target_rows=br, target_cols=bc)}
        tr, tc = int(self.target_rows_spin.value()), int(self.target_cols_spin.value())
        mode = str(self.active_combo.currentData() or "known")
        cr = cc = None
        if mode == "known":
            cr = parse_channel_list(self.rows_edit.text(), br)
            cc = parse_channel_list(self.cols_edit.text(), bc)
            if not cr or not cc:
                raise ValueError(_tr("ui.gesture.error.sets_required"))
        ok, msg = validate_sensor_target(br, bc, tr, tc, cr, cc)
        if not ok:
            raise ValueError(msg)
        kwargs = {"target_rows": tr, "target_cols": tc}
        if mode == "known":
            kwargs.update({"connected_rows": cr, "connected_cols": cc})
        return {"rows": tr, "cols": tc, "known": mode == "known",
                "connected_rows": cr, "connected_cols": cc,
                "policy": build_connection_policy(br, bc, **kwargs)}

    # ------------------------------------------------------------------ target preconfiguration (P1)
    def target_config(self) -> dict:
        "ZH: 当前目标预选配置摘要（板端/目标尺寸、活动模式、已知集合、是否全尺寸）。 EN: Current target preconfiguration summary (board/target size, active mode, known sets, full-size flag)."""
        return dict(self._target_config or {})

    def _apply_initial_target(self):
        """ZH: 打开向导时应用构造参数或宿主快照中的 target_rows/target_cols/known_rows/known_cols/active_mode。
        EN: Apply target_rows/target_cols/known_rows/known_cols/active_mode from constructor args or the host snapshot on open."""
        req = dict(self._target_request or {})
        keys = ("target_rows", "target_cols", "known_rows", "known_cols", "active_mode")
        has_req = any(req.get(k) is not None for k in keys)
        snap = self.snap or {}
        src = "explicit"
        if not has_req and any(snap.get(k) is not None for k in keys):
            req = {k: snap.get(k) for k in keys}
            has_req = True
            src = "snapshot"
        if not has_req:
            self._target_config = {"board_rows": self.board_rows, "board_cols": self.board_cols,
                                   "target_rows": self.board_rows, "target_cols": self.board_cols,
                                   "active_mode": "known", "known_rows": None, "known_cols": None,
                                   "full_board": True, "source": "default"}
            return dict(self._target_config)
        return self.configure_target(**req, _initial=True, _source=src)

    def configure_target(self, target_rows: Optional[int] = None, target_cols: Optional[int] = None,
                         known_rows=None, known_cols=None, active_mode: Optional[str] = None,
                         *, _initial: bool = False, _source: str = "explicit") -> dict:
        """ZH: 公开配置目标样片尺寸与已知活动通道集合（P1 / 13 小阵列）：
        - 目标等于板端尺寸 → 保持全尺寸行为（取消小阵列勾选、忽略已知集合）；
        - 目标小于板端且给出 known_rows/known_cols → 勾选小阵列、active=known、填入 rows_edit/cols_edit，
          未列入的板端通道由现有策略作为未接/补集（不参与识别）；
        - 目标小于板端但未给集合（或 active_mode='unknown'）→ active=unknown，rows_edit/cols_edit 留空禁用，
          绝不静默假定前 N 路，活动集合由划线检测后请用户确认未接。
        EN: Public configuration of the target sensor size and known active channel sets (P1 / 13 small array):
        target == board size keeps full-size behaviour (small-array unchecked, known sets ignored); a smaller
        target with known_rows/known_cols selects small array + active=known and fills rows_edit/cols_edit
        (unlisted board channels are unused/complement under the existing policy); a smaller target without
        known sets (or active_mode='unknown') selects active=unknown with empty disabled edits — the first N
        channels are never silently assumed and the active set must be detected/confirmed from swipes."""
        if self.state not in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED):
            raise ValueError("cannot reconfigure target while a swipe round is active")
        br, bc = int(self.board_rows or 12), int(self.board_cols or 12)
        self._target_error = ""
        kr = kc = None
        err = ""
        try:
            if known_rows is not None:
                kr = coerce_known_channels(known_rows, br)
            if known_cols is not None:
                kc = coerce_known_channels(known_cols, bc)
        except ValueError as exc:
            err = str(exc)
            kr = kc = None
        tr = int(target_rows) if target_rows is not None and str(target_rows) != "" else None
        tc = int(target_cols) if target_cols is not None and str(target_cols) != "" else None
        if (tr is None or tc is None) and kr is not None and kc is not None:
            tr = len(kr) if tr is None else tr
            tc = len(kc) if tc is None else tc
        if tr is None:
            tr = br
        if tc is None:
            tc = bc
        tr = max(1, min(32, int(tr)))
        tc = max(1, min(32, int(tc)))
        full = (tr == br and tc == bc)
        req_mode = str(active_mode or "").strip().lower()
        for w in (self.small_cb, self.target_rows_spin, self.target_cols_spin, self.active_combo):
            w.blockSignals(True)
        try:
            if full:
                self.small_cb.setChecked(False)
                self.target_rows_spin.setValue(max(1, min(32, br)))
                self.target_cols_spin.setValue(max(1, min(32, bc)))
                self.active_combo.setCurrentIndex(max(0, self.active_combo.findData("known")))
                self.rows_edit.setText("")
                self.cols_edit.setText("")
                mode = "known"
                used_rows = used_cols = None
            else:
                self.small_cb.setChecked(True)
                self.target_rows_spin.setValue(tr)
                self.target_cols_spin.setValue(tc)
                has_known = (kr is not None and kc is not None and req_mode != "unknown")
                if req_mode == "known":
                    mode = "known"
                elif has_known:
                    mode = "known"
                else:
                    mode = "unknown"
                self.active_combo.setCurrentIndex(max(0, self.active_combo.findData(mode)))
                if mode == "known":
                    self.rows_edit.setText(format_channel_list(kr, "") if kr is not None else "")
                    self.cols_edit.setText(format_channel_list(kc, "") if kc is not None else "")
                    used_rows, used_cols = kr, kc
                else:
                    self.rows_edit.setText("")
                    self.cols_edit.setText("")
                    used_rows = used_cols = None
        finally:
            for w in (self.small_cb, self.target_rows_spin, self.target_cols_spin, self.active_combo):
                w.blockSignals(False)
        self.target_rows = int(self.target_rows_spin.value())
        self.target_cols = int(self.target_cols_spin.value())
        self._target_request = {"target_rows": target_rows, "target_cols": target_cols,
                                "known_rows": known_rows, "known_cols": known_cols, "active_mode": active_mode}
        self._target_config = {"board_rows": br, "board_cols": bc,
                               "target_rows": (br if full else tr), "target_cols": (bc if full else tc),
                               "active_mode": mode, "known_rows": used_rows, "known_cols": used_cols,
                               "full_board": bool(full), "source": str(_source or "explicit")}
        self._target_error = str(err or "")
        self._update_setup_hints()
        if not _initial:
            self._refresh_header()
            self._refresh_all()
        return dict(self._target_config)

    # ------------------------------------------------------------------ start / stop
    def _reset_round_state(self):
        self.recognizer = None
        self.rec = None
        self.candidate = None
        self.axis_results = {}
        self.axis_runs = {"horizontal": [], "vertical": []}
        self.last_runs = {}
        self.check_result = None
        self.baseline_report = None
        self.binding = None
        self.owned_sid = None
        self._pending_abort = None
        self._axis_swap_confirmed = False
        self._unused_confirmed = False
        self._stopping_owned = False
        self._target_seconds = None
        self._order_plain = {"board": "", "recognized": ""}
        self._stop_replay()

    def start(self, rate_hz: Optional[float] = None, reuse: bool = False) -> tuple:
        """ZH: 用户明确点击后开始：启动自己拥有的临时会话，或只读复用已有连续流；开始采集基线。
        EN: Start after an explicit user click: start the wizard-owned temporary session or reuse an
        existing stream read-only; then collect the stationary baseline."""
        if self.state not in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED) or self._listening:
            return False, _tr("ui.gesture.error.already_active")
        self._apply_snapshot(self._host_snapshot())
        for w in (self.start_btn, self.reuse_btn):
            w.setEnabled(False)
        try:
            target = self._resolve_target()
        except Exception as exc:
            self._message(str(exc), "error")
            self._update_setup_hints()
            return False, str(exc)
        snap = self.snap
        if not snap.get("available", True):
            msg = _tr("ui.gesture.error.board_missing")
            self._message(msg, "error")
            self._update_setup_hints()
            return False, msg
        locked = str(snap.get("locked_reason") or "")
        if locked:
            msg = _tr("ui.gesture.error.locked", reason=locked)
            self._message(msg, "error")
            self._update_setup_hints()
            return False, msg
        self._reset_round_state()
        self.policy = target["policy"]
        self.target_rows, self.target_cols = int(target["rows"]), int(target["cols"])
        cb = self.on_engine_frame
        if reuse:
            if not snap.get("can_reuse"):
                msg = _tr("ui.gesture.error.no_reusable_stream")
                self._message(msg, "error")
                self._update_setup_hints()
                return False, msg
            if not self.host.subscribe(cb):
                msg = _tr("ui.gesture.error.subscribe_failed")
                self._message(msg, "error")
                self._update_setup_hints()
                return False, msg
            self._listening = True
            self.owns_session = False
            self.owned_sid = snap.get("session_sid")
            self.binding_rate = float(snap.get("rate_hz") or 0.0)
            self._early_sid = self.owned_sid
        else:
            try:
                rate = float(rate_hz if rate_hz is not None else (self.rate_spin.value() or self.snap.get("config_rate_hz") or 100.0))
            except Exception:
                rate = 100.0
            if not self.host.subscribe(cb):
                msg = _tr("ui.gesture.error.subscribe_failed")
                self._message(msg, "error")
                self._update_setup_hints()
                return False, msg
            self._listening = True
            ok, msg = self.host.start_capture(rate)
            if not ok:
                self._remove_listener()
                self._message(msg or _tr("ui.gesture.error.start_failed"), "error")
                self._update_setup_hints()
                return False, msg or _tr("ui.gesture.error.start_failed")
            self.owns_session = True
            self.owned_sid = None
            self.binding_rate = float(rate)
            self._early_sid = None
        self.baseline_report = None
        self._set_state(STATE_BASELINE)
        self._message(_tr("ui.gesture.info.baseline_started") if not reuse else _tr("ui.gesture.info.reuse_started"), "info")
        self._tick_timer.start()
        self._refresh_all()
        return True, ""

    def _remove_listener(self):
        if self._listening:
            try:
                self.host.unsubscribe(self.on_engine_frame)
            except Exception:
                pass
            self._listening = False

    # ------------------------------------------------------------------ raw frame feed (Engine listener signature)
    def on_engine_frame(self, board, session, codes, frame, now_mono, wall):
        """ZH: Engine.add_data_listener 回调签名 (board, session, codes, frame, now_mono, wall)。
        只做快速入队/增量处理，不触碰 Qt 控件；绑定校验与中止在 GUI 线程 poll() 中呈现。
        EN: Engine.add_data_listener callback signature (board, session, codes, frame, now_mono, wall).
        Only fast enqueue/incremental processing; never touches Qt widgets; binding checks and aborts
        are surfaced in the GUI-thread poll()."""
        if self.state not in (STATE_BASELINE, STATE_SWIPE_H, STATE_SWIPE_V, STATE_CHECK):
            return False
        if not self._listening:
            return False
        try:
            board_key = str(getattr(board, "key", "") or "")
            sid = int(getattr(session, "sid", getattr(frame, "sid", 0)) or 0)
            gen = int(getattr(session, "owner_generation", 0) or 0)
            direction = WG.direction_code(getattr(session, "direction", WG.DIR_FWD))
            mhz = int(getattr(session, "mhz_ack", 0) or getattr(session, "mhz_req", 0) or 0)
            rate = (mhz / 1000.0) if mhz > 0 else 0.0
        except Exception:
            return False
        if self.binding is None:
            self.binding = {"board_key": board_key, "sid": sid, "generation": gen,
                            "direction": direction, "rate_hz": rate or self.binding_rate}
            if rate > 0:
                self.binding_rate = rate
            if self.owns_session and self.owned_sid is None:
                self.owned_sid = sid
                try:
                    obs = getattr(self.host, "observe_owned", None)
                    if callable(obs):
                        obs(sid)
                except Exception:
                    pass
        else:
            b = self.binding
            if board_key != b["board_key"]:
                return False
            if sid != b["sid"] or gen != b["generation"] or direction != b["direction"]:
                self._pending_abort = "binding_changed"
                if self.recognizer is not None:
                    try:
                        self.recognizer.abort("binding_changed")
                    except Exception:
                        pass
                return False
            if rate > 0 and self.binding_rate > 0 and abs(rate - self.binding_rate) > max(0.05, 0.002 * self.binding_rate):
                self._pending_abort = "rate_changed"
                if self.recognizer is not None:
                    try:
                        self.recognizer.abort("rate_changed")
                    except Exception:
                        pass
                return False
        if self.recognizer is None:
            try:
                rec = WG.SwipeRecognizer(self.board_rows, self.board_cols, board_key=board_key,
                                         generation=gen, sid=sid, direction=direction,
                                         source=str(getattr(board, "source", "") or ""),
                                         config=self.cfg, policy=self.policy)
                rec.start()
            except Exception:
                self._pending_abort = "recognizer_failed"
                return False
            self.recognizer = rec
            self.rec = rec
        gf = gesture_frame_from_engine(board, session, codes, frame, now_mono, wall)
        if gf is None:
            return False
        if gf.rows != self.board_rows or gf.cols != self.board_cols:
            self._pending_abort = "shape_changed"
            return False
        try:
            return bool(self.recognizer.feed_frame(gf))
        except Exception:
            self._pending_abort = "feed_failed"
            return False

    # ------------------------------------------------------------------ ticking / poll
    def _on_tick(self):
        try:
            self.poll()
        except Exception as exc:  # pragma: no cover - defensive UI guard
            self._message(_tr("ui.gesture.error.internal", detail=str(exc)), "error")

    def poll(self) -> str:
        """ZH: GUI 线程轮询：检查宿主/会话身份、消费识别事件、刷新实时指引与结果。
        EN: GUI-thread poll: verify host/session identity, consume recognizer events and refresh live
        guidance/results."""
        if self.state in (STATE_SETUP, STATE_APPLIED, STATE_CANCELLED, STATE_ABORTED):
            return self.state
        snap = self._apply_snapshot(self._host_snapshot())
        if not snap.get("available", True) or (self.binding and str(snap.get("board_key") or "") != self.binding["board_key"]):
            self._abort_round("board_changed")
            return self.state
        if self._pending_abort:
            reason = self._pending_abort
            self._pending_abort = None
            self._abort_round(reason)
            return self.state
        if self.binding is not None:
            b = self.binding
            active = bool(snap.get("session_active"))
            sid = snap.get("session_sid")
            state_txt = str(snap.get("state") or "idle")
            if not self.owns_session:
                if not active or (sid is not None and int(sid) != int(b["sid"])):
                    self._abort_round("session_ended", stop_owned=False)
                    return self.state
            else:
                if active and self.owned_sid is None and sid is not None:
                    self.owned_sid = int(sid)
                    try:
                        obs = getattr(self.host, "observe_owned", None)
                        if callable(obs):
                            obs(int(sid))
                    except Exception:
                        pass
                if active and sid is not None and int(sid) != int(b["sid"]):
                    self._abort_round("sid_changed", stop_owned=False)
                    return self.state
                if (not active) and state_txt in ("idle", "stop_unconfirmed") and not self._stopping_owned:
                    self._abort_round("disconnected", stop_owned=False)
                    return self.state
            rate_now = float(snap.get("rate_hz") or 0.0)
            if active and rate_now > 0 and self.binding_rate > 0 and abs(rate_now - self.binding_rate) > max(0.05, 0.002 * self.binding_rate):
                self._abort_round("rate_changed")
                return self.state
        rec = self.recognizer
        if rec is not None:
            for ev in rec.drain_events():
                try:
                    self._handle_event(ev)
                except Exception as exc:  # pragma: no cover - defensive
                    self._message(_tr("ui.gesture.error.internal", detail=str(exc)), "error")
                if self.state in (STATE_ABORTED, STATE_CANCELLED, STATE_APPLIED):
                    break
        self._update_live()
        self._refresh_header()
        self._refresh_controls()
        return self.state

    # ------------------------------------------------------------------ event handling
    def _handle_event(self, ev: dict):
        t = ev.get("type")
        if t == "baseline_ready":
            self.baseline_report = dict(ev.get("report") or {})
            if self.state == STATE_BASELINE and self.recognizer is not None:
                self._message(_tr("ui.gesture.info.baseline_ready"), "ok")
                ok, msg = self._arm_axis(AXIS_HORIZONTAL)
                if not ok:
                    self._message(msg, "error")
            return
        if t == "baseline_failed":
            rep = ev.get("report") or {}
            self.baseline_report = dict(rep)
            self._message(self._baseline_detail(rep), "warn")
            return
        if t == "swipe_complete":
            kind = str(ev.get("kind") or "training")
            if kind == "check":
                return
            axis = ev.get("axis")
            res = ev.get("result")
            if axis in self.axis_runs and res is not None:
                self.axis_runs[axis].append(res)
                self.axis_results[axis] = res
                self.last_runs[axis] = (self.recognizer.last_horizontal_run if axis == AXIS_HORIZONTAL
                                        else self.recognizer.last_vertical_run)
                # ZH: 重新训练后旧的轴互换/未接确认失效，必须重新核对。
                # EN: A new training run invalidates earlier axis-swap/unused confirmations.
                self._axis_swap_confirmed = False
                self._unused_confirmed = False
            if axis == AXIS_HORIZONTAL and not self.axis_runs.get("vertical"):
                ok, msg = self._arm_axis(AXIS_VERTICAL)
                if not ok:
                    self._message(msg, "error")
                return
            self._after_training_complete()
            return
        if t == "check_complete":
            res = ev.get("result")
            self.check_result = res
            self.last_runs["check"] = getattr(self.recognizer, "last_check_run", None)
            if self.candidate is not None and res is not None:
                self.candidate = candidate_set_check(self.candidate, res)
                self.candidate_changed.emit()
                if bool(getattr(res, "passed", False)):
                    self._message(_tr("ui.gesture.info.check_passed"), "ok")
                else:
                    self._message(_tr("ui.gesture.info.check_failed"), "error")
            self._set_state(STATE_RESULT)
            self._refresh_result()
            return
        if t == "no_contact":
            self._message(_tr("ui.gesture.warn.no_contact"), "warn")
            state = self.state
            if state == STATE_CHECK:
                ok, msg = self._arm_axis(AXIS_CHECK)
            elif state == STATE_SWIPE_H:
                ok, msg = self._arm_axis(AXIS_HORIZONTAL)
            elif state == STATE_SWIPE_V:
                ok, msg = self._arm_axis(AXIS_VERTICAL)
            else:
                ok, msg = True, ""
            if not ok:
                self._message(msg, "error")
            return
        if t in ("run_error", "error"):
            detail = ev.get("code") or ev.get("reason") or ev.get("detail") or ""
            self._message(_tr("ui.gesture.error.run_error", detail=str(detail)), "error")
            self._set_state(STATE_RESULT if self.candidate is not None else STATE_ABORTED)
            return
        if t == "aborted":
            self._abort_round(str(ev.get("reason") or "aborted"))
            return
        if t == "overflow":
            self._message(_tr("ui.gesture.warn.overflow"), "warn")
            return

    def _arm_error_text(self, arm: dict) -> str:
        err = str(arm.get("error") or "")
        if err == "baseline_not_ok":
            return _tr("ui.gesture.error.baseline_not_ok")
        if err == "bad_phase":
            return _tr("ui.gesture.error.bad_phase", phase=str(arm.get("phase") or ""))
        return _tr("ui.gesture.error.arm_failed", detail=err or str(arm))

    def _arm_axis(self, axis: str, reverse: bool = False) -> tuple:
        rec = self.recognizer
        if rec is None:
            return False, _tr("ui.gesture.error.not_started")
        if axis == AXIS_CHECK:
            if self.candidate is None:
                return False, _tr("ui.gesture.error.no_candidate")
            arm = rec.begin_check(self.candidate, reverse=bool(reverse))
            target_state = STATE_CHECK
        else:
            arm = rec.begin_swipe(axis, reverse=bool(reverse))
            target_state = STATE_SWIPE_H if axis == AXIS_HORIZONTAL else STATE_SWIPE_V
        if not arm.get("ok"):
            return False, self._arm_error_text(arm)
        self._stop_replay()
        self._target_seconds = arm.get("target_seconds")
        self._set_state(target_state)
        self._refresh_all()
        return True, ""

    def _assemble(self) -> Optional[WiringCandidate]:
        h = self.axis_results.get("horizontal")
        v = self.axis_results.get("vertical")
        if h is None or v is None:
            return None
        def _merge(runs):
            if len(runs) <= 1:
                return None
            try:
                return merge_axis_runs(runs[0], runs[-1])
            except Exception:
                return None
        hm = _merge(self.axis_runs.get("horizontal") or [])
        vm = _merge(self.axis_runs.get("vertical") or [])
        prev = self.previous_mapping or self.snap.get("previous_mapping") or self.snap.get("applied_mapping")
        rep = (self.recognizer.baseline_status().get("report") if self.recognizer is not None else None) or self.baseline_report
        try:
            cand = WG.assemble_candidate(h, v, board_rows=self.board_rows, board_cols=self.board_cols,
                                         axis_swap_confirmed=self._axis_swap_confirmed, previous_mapping=prev,
                                         horizontal_merge=hm, vertical_merge=vm, baseline_report=rep,
                                         config=self.cfg, policy=self.policy, unused_confirmed=self._unused_confirmed)
        except Exception as exc:
            self._message(_tr("ui.gesture.error.assemble_failed", detail=str(exc)), "error")
            return None
        return cand

    def _after_training_complete(self):
        cand = self._assemble()
        if cand is None:
            return
        self.candidate = cand
        self.candidate_changed.emit()
        if cand.training_ok and cand.mapping_complete and not cand.has_conflict:
            self._message(_tr("ui.gesture.info.check_started"), "info")
            ok, msg = self._arm_axis(AXIS_CHECK)
            if not ok:
                self._message(msg, "error")
                self._set_state(STATE_RESULT)
                self._refresh_result()
            return
        self._set_state(STATE_RESULT)
        self._refresh_result()
        self._message(_tr("ui.gesture.info.review_required"), "warn")

    def restart_baseline(self) -> bool:
        rec = self.recognizer
        if rec is None or self.state not in (STATE_BASELINE, STATE_SWIPE_H, STATE_SWIPE_V, STATE_CHECK, STATE_RESULT):
            return False
        arm = rec.restart_baseline()
        if not arm.get("ok"):
            self._message(self._arm_error_text(arm), "error")
            return False
        self.axis_results = {}
        self.axis_runs = {"horizontal": [], "vertical": []}
        self.last_runs = {}
        self.candidate = None
        self.check_result = None
        self.baseline_report = None
        self._axis_swap_confirmed = False
        self._unused_confirmed = False
        self.candidate_changed.emit()
        self._set_state(STATE_BASELINE)
        self._message(_tr("ui.gesture.info.baseline_restarted"), "info")
        return True

    def retry_axis(self, axis: str, reverse: bool = False) -> tuple:
        axis = AXIS_HORIZONTAL if axis in (AXIS_HORIZONTAL, "h", "horizontal") else AXIS_VERTICAL
        if self.state != STATE_RESULT:
            return False, _tr("ui.gesture.error.retry_not_ready")
        ok, msg = self._arm_axis(axis, reverse=bool(reverse))
        if ok:
            self._message(_tr("ui.gesture.info.retry_started", axis=_tr("ui.gesture.axis.horizontal" if axis == AXIS_HORIZONTAL else "ui.gesture.axis.vertical"), mode=_tr("ui.gesture.mode.reverse") if reverse else _tr("ui.gesture.mode.forward")), "info")
        else:
            self._message(msg, "error")
        return ok, msg

    def redo_check(self) -> tuple:
        if self.candidate is None or self.state != STATE_RESULT:
            return False, _tr("ui.gesture.error.check_not_ready")
        if not (self.candidate.training_ok and self.candidate.mapping_complete and not self.candidate.has_conflict):
            return False, _tr("ui.gesture.error.check_not_ready")
        ok, msg = self._arm_axis(AXIS_CHECK)
        if not ok:
            self._message(msg, "error")
        return ok, msg

    # ------------------------------------------------------------------ confirmations
    def confirm_axis_swap(self, confirmed: bool = True) -> bool:
        if self.candidate is None or not self.candidate.axis_swap:
            return False
        self._axis_swap_confirmed = bool(confirmed)
        self.candidate = candidate_set_axis_swap_confirmed(self.candidate, bool(confirmed))
        self.candidate_changed.emit()
        if confirmed and self.candidate.auto_applicable:
            self._message(_tr("ui.gesture.info.ready_to_apply"), "ok")
        else:
            self._message(_tr("ui.gesture.info.axis_swap_confirmed" if confirmed else "ui.gesture.info.axis_swap_unconfirmed"), "info")
        self._refresh_result()
        self._refresh_controls()
        return True

    def confirm_unused(self, confirmed: bool = True) -> bool:
        if self.candidate is None or not self.candidate.unused_required:
            return False
        self._unused_confirmed = bool(confirmed)
        self.candidate = candidate_set_unused_confirmed(self.candidate, bool(confirmed))
        self.candidate_changed.emit()
        if confirmed and self.candidate.auto_applicable:
            self._message(_tr("ui.gesture.info.ready_to_apply"), "ok")
        else:
            self._message(_tr("ui.gesture.info.unused_confirmed" if confirmed else "ui.gesture.info.unused_unconfirmed"), "info")
        self._refresh_result()
        self._refresh_controls()
        return True

    # ------------------------------------------------------------------ replay
    def _replay_run(self, which: str):
        which = str(which or "").strip().lower()
        if which in ("check", "l", "核对"):
            run = self.last_runs.get("check")
            if run is None and self.recognizer is not None:
                run = getattr(self.recognizer, "last_check_run", None)
            return run, "check"
        if which in ("vertical", "v", "纵划", "竖划"):
            run = self.last_runs.get("vertical")
            if run is None and self.recognizer is not None:
                run = getattr(self.recognizer, "last_vertical_run", None)
            return run, "vertical"
        run = self.last_runs.get("horizontal")
        if run is None and self.recognizer is not None:
            run = getattr(self.recognizer, "last_horizontal_run", None)
        return run, "horizontal"

    def _replay_points(self, run, which: str) -> list:
        cand = self.candidate
        sr = cand.sensor_rows if cand is not None and getattr(cand, "sensor_rows", 0) else self.target_rows
        sc = cand.sensor_cols if cand is not None and getattr(cand, "sensor_cols", 0) else self.target_cols
        sr = max(1, int(sr or self.board_rows))
        sc = max(1, int(sc or self.board_cols))
        points: list = []
        try:
            r_arr = np.asarray(run.row_s, dtype=np.float64)
            c_arr = np.asarray(run.col_s, dtype=np.float64)
            n = int(min(len(r_arr), len(c_arr)))
        except Exception:
            return points
        for i in range(n):
            try:
                br = int(np.argmax(r_arr[i])) + 1
                bc = int(np.argmax(c_arr[i])) + 1
            except Exception:
                points.append(None)
                continue
            mapped = None
            if cand is not None and cand.mapping_complete:
                mapped = cand.sensor_for_board(br, bc)
            if mapped is not None:
                points.append((max(0, min(sr - 1, int(mapped[0]) - 1)), max(0, min(sc - 1, int(mapped[1]) - 1))))
            else:
                points.append((max(0, min(sr - 1, br - 1)), max(0, min(sc - 1, bc - 1))))
        return points

    def start_replay(self, which: str = "horizontal") -> dict:
        """ZH: 重放刚才的划动（横/竖/核对）：按降维时间序列还原热点移动轨迹。 EN: Replay the last swipe (horizontal/vertical/check) from its reduced time series."""
        run, tag = self._replay_run(which)
        if run is None:
            msg = _tr("ui.gesture.info.no_replay_data")
            self._message(msg, "info")
            return {"started": False, "message": msg}
        points = self._replay_points(run, tag)
        if not points:
            msg = _tr("ui.gesture.info.no_replay_data")
            self._message(msg, "info")
            return {"started": False, "message": msg}
        dur = max(0.6, min(2.4, float(getattr(run, "duration", 1.0) or 1.0))) / max(0.1, float(self.REPLAY_SPEED))
        self._replay = {"which": tag, "points": points, "index": 0, "started": time.monotonic(),
                        "duration": dur, "frames": len(points)}
        self._replaying = True
        self.guide.mode = "replay"
        self.guide.sensor_rows = (self.candidate.sensor_rows if self.candidate is not None else self.target_rows) or self.target_rows
        self.guide.sensor_cols = (self.candidate.sensor_cols if self.candidate is not None else self.target_cols) or self.target_cols
        self.guide.set_replay(points, 0, total_seconds=float(getattr(run, "duration", 0.0) or 0.0))
        self.prompt_label.setText(_tr("ui.gesture.prompt.replay"))
        self.live_label.setText(_tr("ui.gesture.live.replay", frames=len(points)))
        self.warn_label.setText("")
        self._replay_timer.start()
        return {"started": True, "which": tag, "frames": len(points), "duration": dur}

    def _replay_tick(self):
        if not self._replaying or not self._replay:
            self._replay_timer.stop()
            return
        rp = self._replay
        elapsed = time.monotonic() - float(rp.get("started", 0.0))
        dur = max(0.05, float(rp.get("duration", 1.0)))
        frac = max(0.0, min(1.0, elapsed / dur))
        idx = int(round(frac * max(0, int(rp.get("frames", 1)) - 1)))
        rp["index"] = idx
        self.guide.set_replay(rp.get("points") or [], idx)
        if frac >= 1.0:
            self._replay_timer.stop()
            # ZH: 结束后保留终帧一小段时间，再恢复当前步骤提示。
            # EN: Keep the final frame briefly, then restore the current step prompt.
            QTimer.singleShot(220, self._stop_replay)

    def _stop_replay(self):
        try:
            self._replay_timer.stop()
        except Exception:
            pass
        was = bool(self._replaying)
        self._replaying = False
        self._replay = {}
        if was:
            self._refresh_prompt()

    def replay_state(self) -> dict:
        rp = self._replay or {}
        return {"active": bool(self._replaying), "which": rp.get("which"),
                "index": int(rp.get("index", 0) or 0), "frames": int(rp.get("frames", 0) or 0)}

    # ------------------------------------------------------------------ manual fix
    def open_manual_dialog(self) -> bool:
        """ZH: 手工补齐/修正：优先宿主自定义编辑器，否则打开内置映射对话框；修正后必须重做 L 形核对。
        EN: Manual fill/fix: prefer a host-provided editor, otherwise open the built-in mapping dialog; a new L-path check is required afterwards."""
        res = None
        try:
            res = self.host.manual_edit(self.candidate)
        except Exception:
            res = None
        if res is not None:
            return self.apply_manual_candidate(res)
        sr = self.candidate.sensor_rows if self.candidate is not None else self.target_rows
        sc = self.candidate.sensor_cols if self.candidate is not None else self.target_cols
        prev = self.previous_mapping or self.snap.get("previous_mapping") or self.snap.get("applied_mapping")
        dlg = ManualMappingDialog(self.candidate, board_rows=self.board_rows, board_cols=self.board_cols,
                                  sensor_rows=sr, sensor_cols=sc, previous_mapping=prev,
                                  colors=self.colors, parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.candidate is not None:
            return self.apply_manual_candidate(dlg.candidate)
        return False

    def apply_manual_candidate(self, doc) -> bool:
        """ZH: 采用手工修正候选（字典或 WiringCandidate）；清理旧核对结果并进入“重做核对”。
        EN: Adopt a manually fixed candidate (dict or WiringCandidate); clear the old check and require a new one."""
        prev = self.previous_mapping or self.snap.get("previous_mapping") or self.snap.get("applied_mapping")
        try:
            cand = doc if isinstance(doc, WiringCandidate) else candidate_from_mapping_dict(doc, previous_mapping=prev, config=self.cfg)
        except Exception as exc:
            self._message(_tr("ui.gesture.manual.invalid", detail=str(exc)), "error")
            return False
        self.candidate = cand
        self._axis_swap_confirmed = bool(cand.axis_swap_confirmed) if cand.axis_swap else True
        self._unused_confirmed = bool(cand.unused_confirmed or not cand.unused_required)
        if cand.sensor_rows and cand.sensor_cols:
            self.target_rows, self.target_cols = int(cand.sensor_rows), int(cand.sensor_cols)
        self.candidate_changed.emit()
        try:
            self.manual_requested.emit(cand.to_dict())
        except Exception:
            pass
        has_baseline = bool(self.recognizer is not None and self.recognizer.baseline_status().get("ok"))
        if has_baseline and cand.training_ok and cand.mapping_complete and not cand.has_conflict:
            ok, msg = self._arm_axis(AXIS_CHECK)
            if not ok:
                self._message(msg, "error")
                self._set_state(STATE_RESULT)
                self._refresh_result()
            return True
        self._set_state(STATE_RESULT)
        self._refresh_result()
        self._message(_tr("ui.gesture.info.manual_needs_check"), "warn")
        return True

    # ------------------------------------------------------------------ apply / preset / cancel / abort
    def _apply_block_reason(self) -> str:
        cand = self.candidate
        if self.state in (STATE_CANCELLED, STATE_ABORTED):
            return _tr("ui.gesture.block.cancelled")
        if self.state == STATE_APPLIED:
            return _tr("ui.gesture.block.applied")
        if cand is None:
            return _tr("ui.gesture.block.no_candidate")
        if cand.size_provisional:
            return _tr("ui.gesture.block.size_provisional")
        if cand.has_conflict:
            return _tr("ui.gesture.block.conflict")
        if not cand.mapping_complete:
            return _tr("ui.gesture.block.incomplete")
        if cand.axis_swap and not cand.axis_swap_confirmed:
            return _tr("ui.gesture.block.axis_swap_unconfirmed")
        if cand.unused_required and not cand.unused_confirmed:
            return _tr("ui.gesture.block.unused_unconfirmed")
        if not cand.check_passed:
            return _tr("ui.gesture.block.check_required")
        if not cand.auto_applicable:
            return _tr("ui.gesture.block.not_trainable")
        return ""

    def _can_apply(self) -> bool:
        return not bool(self._apply_block_reason())

    def apply(self) -> tuple:
        """ZH: 仅当两轴训练、独立 L 形核对、轴互换/未接确认全部通过时应用；先停自己拥有的临时会话。
        EN: Apply only when both axes, independent L-path check and axis-swap/unused confirmations all
        pass; stop the wizard-owned temporary session first."""
        reason = self._apply_block_reason()
        if reason:
            msg = _tr("ui.gesture.error.apply_blocked", reason=reason)
            self._message(msg, "error")
            return False, msg
        stop_info = {"stopped": False, "reason": "not_owned"}
        if self.owns_session:
            stop_info = self._stop_owned_session("apply")
        try:
            ok, msg = self.host.apply_candidate(self.candidate)
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            text = msg or _tr("ui.gesture.error.apply_failed")
            self._message(text, "error")
            self._refresh_controls()
            return False, text
        payload = {"outcome": "applied", "message": msg, "candidate": self.candidate.to_dict(),
                   "host_message": msg, "stop": stop_info,
                   "board_key": self.binding.get("board_key") if self.binding else self.board_key}
        self._last_applied = payload
        self._remove_listener()
        self._tick_timer.stop()
        self._stop_replay()
        self.state = STATE_APPLIED
        self.state_changed.emit(self.state)
        self._message(msg or _tr("ui.gesture.info.applied"), "ok")
        self._refresh_all()
        self.applied.emit(payload)
        self.finished.emit(payload)
        return True, msg

    def save_preset(self, name: Optional[str] = None) -> tuple:
        reason = self._apply_block_reason()
        if reason:
            msg = _tr("ui.gesture.error.preset_blocked", reason=reason)
            self._message(msg, "error")
            return False, msg
        pname = str(name or "").strip() or _tr("ui.gesture.preset.default_name", label=self.board_label,
                                               time=time.strftime("%Y-%m-%d %H:%M"))
        try:
            ok, msg = self.host.save_preset(self.candidate, pname)
        except Exception as exc:
            ok, msg = False, str(exc)
        text = msg or (_tr("ui.gesture.info.preset_saved", name=pname) if ok else _tr("ui.gesture.error.preset_failed"))
        self._message(text, "ok" if ok else "error")
        if ok:
            self._last_preset = {"name": pname, "message": text}
        return bool(ok), text

    def _stop_owned_session(self, reason: str = "stopped") -> dict:
        """ZH: 只停止向导自己启动且 sid 仍一致的临时会话；绝不停止复用流或其它板。
        EN: Stop only the temporary session started here whose sid still matches; never stop a reused stream or another board."""
        if not self.owns_session:
            self._last_stop = {"stopped": False, "reason": "not_owned"}
            return dict(self._last_stop)
        snap = self._host_snapshot()
        if self.binding is not None and snap.get("board_key") and str(snap.get("board_key")) != str(self.binding.get("board_key")):
            self._last_stop = {"stopped": False, "reason": "board_changed"}
            return dict(self._last_stop)
        if not snap.get("session_active"):
            self._last_stop = {"stopped": False, "reason": "not_active"}
            return dict(self._last_stop)
        sid = self.owned_sid
        if sid is None and snap.get("session_active"):
            sid = snap.get("session_sid")
        if sid is None:
            self._last_stop = {"stopped": False, "reason": "no_session"}
            return dict(self._last_stop)
        if snap.get("session_sid") not in (None, sid) and int(snap.get("session_sid")) != int(sid):
            self._last_stop = {"stopped": False, "reason": "sid_changed", "owned_sid": sid,
                               "current_sid": snap.get("session_sid")}
            return dict(self._last_stop)
        try:
            ok, msg = self.host.stop_capture(int(sid))
        except Exception as exc:
            ok, msg = False, str(exc)
        self._last_stop = {"stopped": bool(ok), "reason": reason, "sid": int(sid), "message": str(msg or ""),
                           "board_key": (snap.get("board_key") or self.board_key)}
        if ok:
            self._stopping_owned = True
        return dict(self._last_stop)

    def cancel(self, reason: str = "cancelled") -> dict:
        """ZH: 取消/关闭：停止自己拥有的临时会话（按正常 STOP），保留原接线，不应用任何候选。
        EN: Cancel/close: stop the wizard-owned temporary session (normal STOP), keep the existing wiring and apply nothing."""
        if self.state == STATE_CANCELLED:
            return {"outcome": "cancelled", "stop": dict(self._last_stop), "state": self.state}
        if self.state == STATE_APPLIED:
            return {"outcome": "applied", "state": self.state}
        stop_info = self._stop_owned_session(reason) if self.owns_session else {"stopped": False, "reason": "not_owned"}
        self._remove_listener()
        self._tick_timer.stop()
        self._stop_replay()
        self.state = STATE_CANCELLED
        self.state_changed.emit(self.state)
        self._message(_tr("ui.gesture.info.cancelled"), "info")
        self._refresh_all()
        payload = {"outcome": "cancelled", "stop": stop_info, "state": self.state,
                   "candidate": self.candidate.to_dict() if self.candidate is not None else None}
        self.cancelled.emit()
        self.finished.emit(payload)
        return payload

    def _abort_round(self, reason: str, *, stop_owned: bool = True):
        if self.state in (STATE_CANCELLED, STATE_APPLIED, STATE_ABORTED):
            return
        stop_info = {"stopped": False, "reason": "not_owned"}
        if stop_owned and self.owns_session:
            stop_info = self._stop_owned_session(reason)
        self._remove_listener()
        self._tick_timer.stop()
        self._stop_replay()
        self.last_abort = {"reason": str(reason), "stop": stop_info, "state": self.state,
                           "binding": dict(self.binding) if self.binding else None}
        self.candidate = None
        self.check_result = None
        self.recognizer = None
        self.rec = None
        self.candidate_changed.emit()
        self.state = STATE_ABORTED
        self.state_changed.emit(self.state)
        key = "ui.gesture.abort." + str(reason)
        text = _tr(key)
        if text == "[" + key + "]":
            text = _tr("ui.gesture.abort.generic", reason=str(reason))
        self._message(text, "error")
        self._refresh_all()
        self.finished.emit({"outcome": "aborted", "reason": str(reason), "stop": stop_info,
                            "binding": dict(self.binding) if self.binding else None})

    # ------------------------------------------------------------------ refresh helpers
    def _message(self, text: str, level: str = "info"):
        self._last_message = str(text or "")
        self._last_level = str(level or "info")
        c = self.colors
        color = {"ok": c["ok"], "warn": c["warn"], "error": c["error"]}.get(self._last_level, c["weak"])
        self.msg_label.setText(self._last_message)
        self.msg_label.setStyleSheet("color:%s;font-weight:600;" % color)
        if self._last_level == "error":
            try:
                self.host.notify("WARN", self._last_message)
            except Exception:
                pass

    def _guide_dims(self) -> tuple:
        if (self.candidate is not None and self.candidate.sensor_rows and self.candidate.sensor_cols
                and self.state in (STATE_RESULT, STATE_APPLIED, STATE_CANCELLED, STATE_ABORTED)):
            return int(self.candidate.sensor_rows), int(self.candidate.sensor_cols)
        return max(1, int(self.target_rows or self.board_rows)), max(1, int(self.target_cols or self.board_cols))

    def _baseline_detail(self, rep: dict) -> str:
        if not isinstance(rep, dict):
            return ""
        texts: list = []
        for r in (rep.get("reasons") or []):
            if isinstance(r, dict):
                code = str(r.get("code") or "")
                extra: list = []
                pos: list = []
                for ln in (r.get("lines") or []):
                    if isinstance(ln, dict):
                        pos.append(("R" if ln.get("group") == GROUP_ROW else "C") + str(ln.get("index")))
                for x in (r.get("rows") or []):
                    pos.append("R" + str(x))
                for x in (r.get("cols") or []):
                    pos.append("C" + str(x))
                if pos:
                    extra.append(_tr("ui.gesture.baseline.positions", positions=", ".join(pos)))
                if r.get("bad_cells") is not None and code == "baseline_bad_cells":
                    extra.append(_tr("ui.gesture.baseline.bad_count", count=r.get("bad_cells")))
                texts.append(reason_text(code) + ("（" + "；".join(extra) + "）" if extra else ""))
            else:
                texts.append(reason_text(str(r)))
        wtexts = [reason_text(str(w.get("code") if isinstance(w, dict) else w)) for w in (rep.get("warnings") or [])]
        gtexts = [guidance_text(str(g)) for g in (rep.get("guidance") or [])]
        parts = []
        if texts:
            parts.append(_tr("ui.gesture.baseline.reasons", reasons="；".join(texts)))
        if wtexts:
            parts.append(_tr("ui.gesture.baseline.warnings", warnings="；".join(wtexts)))
        if gtexts:
            parts.append(_tr("ui.gesture.baseline.guidance", guidance="；".join(gtexts)))
        return " ".join(parts)

    def _refresh_prompt(self):
        if self._replaying:
            self.prompt_label.setText(_tr("ui.gesture.prompt.replay"))
            return
        state = self.state
        if state == STATE_SETUP:
            self.prompt_label.setText(_tr("ui.gesture.prompt.setup"))
            self.guide.set_guide("idle", sensor_rows=self._guide_dims()[0], sensor_cols=self._guide_dims()[1])
            self.live_label.setText("")
            self.warn_label.setText("")
            return
        if state == STATE_BASELINE:
            self.guide.set_guide("baseline", sensor_rows=self._guide_dims()[0], sensor_cols=self._guide_dims()[1], progress=0.0)
            self.prompt_label.setText(_tr("ui.gesture.prompt.baseline"))
            rec = self.recognizer
            if rec is None:
                self.live_label.setText(_tr("ui.gesture.live.waiting_first"))
                self.warn_label.setText("")
                return
            bs = rec.baseline_status()
            dur = float(bs.get("duration_s") or 0.0)
            self.live_label.setText(_tr("ui.gesture.live.baseline", seconds=f"{dur:.1f}", need=_fmt_seconds(bs.get("min_seconds", 1.0)),
                                        frames=int(bs.get("frames") or 0), min_frames=int(bs.get("min_frames") or 10),
                                        rate=_fmt_rate(bs.get("rate_hz") or rec.rate_estimate())))
            rep = bs.get("report") or {}
            detail = self._baseline_detail(rep) if rep else ""
            self.warn_label.setText(detail if (detail and (bs.get("ready") and not bs.get("ok") or not bs.get("ready"))) else "")
            return
        if state in (STATE_SWIPE_H, STATE_SWIPE_V, STATE_CHECK):
            rec = self.recognizer
            live = rec.live_status() if rec is not None else {}
            axis = AXIS_HORIZONTAL if state == STATE_SWIPE_H else (AXIS_VERTICAL if state == STATE_SWIPE_V else AXIS_CHECK)
            target = live.get("target_seconds") or self._target_seconds
            if target is None and rec is not None:
                try:
                    target = rec.target_seconds(axis)
                except Exception:
                    target = None
            sr, sc = self._guide_dims()
            mode = "horizontal" if state == STATE_SWIPE_H else ("vertical" if state == STATE_SWIPE_V else "check")
            elapsed = float(live.get("elapsed_s") or 0.0)
            progress = (elapsed / float(target)) if target else 0.0
            progress = max(0.0, min(1.0, progress))
            cov = live.get("coverage") or {}
            if state == STATE_CHECK:
                comb = cov.get("combined") or {"detected": live.get("primary_detected", 0), "total": live.get("primary_total", 0)}
                detected, total = int(comb.get("detected", 0) or 0), int(comb.get("total", 0) or 0)
                self.prompt_label.setText(_tr("ui.gesture.prompt.check", seconds=_fmt_seconds(target)))
            else:
                detected = int(live.get("primary_detected", 0) or 0)
                total = int(live.get("primary_total", 0) or 0)
                key = "ui.gesture.prompt.swipe_h" if state == STATE_SWIPE_H else "ui.gesture.prompt.swipe_v"
                self.prompt_label.setText(_tr(key, seconds=_fmt_seconds(target)))
            self.guide.set_guide(mode, sensor_rows=sr, sensor_cols=sc, progress=progress, covered=detected)
            rate_now = live.get("rate_hz") or (rec.rate_estimate() if rec is not None else 0.0)
            self.live_label.setText(_tr("ui.gesture.live.swipe", detected=detected, total=total,
                                        rate=_fmt_rate(rate_now), target=_fmt_seconds(target), elapsed=f"{elapsed:.1f}"))
            warns: list = []
            if live.get("too_fast"):
                warns.append(_tr("ui.gesture.warn.too_fast"))
            if live.get("contact") and target and elapsed >= 0.9 * float(target):
                warns.append(_tr("ui.gesture.warn.release"))
            if live.get("local_gap"):
                warns.append(_tr("ui.gesture.warn.local_gap", frames=int(live.get("local_gap_max", 0) or 0)))
            elif int(live.get("dropped_frames", 0) or 0) > 0:
                warns.append(_tr("ui.gesture.warn.dropped", frames=int(live.get("dropped_frames", 0) or 0)))
            self.warn_label.setText(" ｜ ".join(warns))
            self.warn_label.setStyleSheet("color:%s;font-weight:600;" % (self.colors["error"] if live.get("too_fast") else self.colors["warn"]))
            return
        if state == STATE_RESULT:
            self.prompt_label.setText(_tr("ui.gesture.prompt.result"))
        elif state == STATE_APPLIED:
            self.prompt_label.setText(_tr("ui.gesture.prompt.applied"))
        elif state == STATE_CANCELLED:
            self.prompt_label.setText(_tr("ui.gesture.prompt.cancelled"))
        elif state == STATE_ABORTED:
            self.prompt_label.setText(_tr("ui.gesture.prompt.aborted"))
        else:
            self.prompt_label.setText(_tr("ui.gesture.prompt.setup"))
        sr, sc = self._guide_dims()
        self.guide.set_guide("idle", sensor_rows=sr, sensor_cols=sc)
        if state in (STATE_RESULT, STATE_APPLIED, STATE_CANCELLED, STATE_ABORTED):
            self.live_label.setText("")
            self.warn_label.setText("")

    def _refresh_stepper(self):
        keys = ("ui.gesture.step.align", "ui.gesture.step.baseline", "ui.gesture.step.horizontal",
                "ui.gesture.step.vertical", "ui.gesture.step.check", "ui.gesture.step.apply")
        active = STEP_INDEX.get(self.state, -1)
        c = self.colors
        for i, lab in enumerate(self.step_labels):
            text = _tr(keys[i])
            lab.setText(f"{i + 1} {text}")
            lab.setToolTip(text)
            if active >= 0 and i == active:
                lab.setStyleSheet(f"QLabel{{background:{c['accent']};color:{c['onAccent']};border-radius:5px;padding:2px 4px;font-weight:600;}}")
            elif active >= 0 and i < active:
                lab.setStyleSheet(f"QLabel{{background:{c['okBg']};color:{c['ok']};border-radius:5px;padding:2px 4px;}}")
            else:
                lab.setStyleSheet(f"QLabel{{background:{c['panelAlt']};color:{c['muted']};border-radius:5px;padding:2px 4px;}}")

    def _channel_map(self, cand: WiringCandidate) -> dict:
        out: dict = {}
        for ch in (cand.channels or ()):
            if not isinstance(ch, dict):
                continue
            try:
                out[(str(ch.get("group")), int(ch.get("board", 0)))] = ch
            except Exception:
                continue
        return out

    def _chip_items(self, cand: WiringCandidate, group: str) -> list:
        dim = cand.board_rows if group == GROUP_ROW else cand.board_cols
        prefix = "R" if group == GROUP_ROW else "C"
        cmap = self._channel_map(cand)
        vals = cand.row_to_sensor if group == GROUP_ROW else cand.col_to_sensor
        unused = set(cand.unused_rows if group == GROUP_ROW else cand.unused_cols)
        items: list = []
        for b in range(1, int(dim) + 1):
            ch = cmap.get((group, b))
            if ch is not None:
                status = str(ch.get("status") or "review")
                reasons = [str(x) for x in (ch.get("reasons") or [])]
                target = ch.get("target")
                target_label = ch.get("target_label")
            else:
                v = vals[b - 1] if b - 1 < len(vals) else None
                target = v
                target_label = None if v is None else (prefix + str(int(v)))
                if v is not None:
                    status = "review"
                elif b in unused:
                    status = "unused"
                else:
                    status = "unresolved"
                reasons = []
            if status == "unused" and cand.unused_required and not cand.unused_confirmed:
                kind = "unconfirmed"
            elif status == "confirmed":
                kind = "confirmed"
            elif status in ("missing", "extra", "unused", "unresolved", "review"):
                kind = status
            else:
                kind = "review"
            tip_bits = [status]
            if target_label:
                tip_bits.append(str(target_label))
            if reasons:
                tip_bits.append("；".join(reason_text(x) for x in reasons))
            items.append({"text": f"{prefix}{b}", "kind": kind, "tooltip": " · ".join(tip_bits)})
        return items

    def _order_texts(self) -> dict:
        cand = self.candidate
        if cand is None:
            return {"board": "", "recognized": ""}
        cmap = self._channel_map(cand)
        c = self.colors
        def tok(text: str, board: Optional[int], group: str, extra: Optional[str] = None) -> str:
            ch = cmap.get((group, int(board))) if board is not None else None
            status = str(ch.get("status")) if ch is not None else ""
            if status in ("missing", "extra"):
                return f'<span style="color:{c["error"]};font-weight:600;">{text}</span>{extra or ""}'
            if status in ("review", "unresolved"):
                return f'<span style="color:{c["warn"]};font-weight:600;">{text}</span>{extra or ""}'
            return text + (extra or "")
        board_rich_lines: list = []
        board_plain_lines: list = []
        recog_rich_lines: list = []
        recog_plain_lines: list = []
        # horizontal = sensor columns | ZH: 横向=传感器列
        hres = self.axis_results.get("horizontal")
        hgroup = cand.order_horizontal_group or (GROUP_ROW if cand.axis_swap else GROUP_COL)
        hpref = "R" if hgroup == GROUP_ROW else "C"
        h_unused = cand.unused_rows if hgroup == GROUP_ROW else cand.unused_cols
        h_board_src = list(hres.pass_order) if (hres is not None and hres.pass_order) else list(cand.order_horizontal)
        if h_board_src:
            b_rich = " → ".join(tok(f"{hpref}{int(b)}", int(b), hgroup) for b in h_board_src)
            b_plain = " → ".join(f"{hpref}{int(b)}" for b in h_board_src)
        else:
            b_rich = b_plain = _tr("ui.gesture.result.none")
        recog: list = []
        recog_plain: list = []
        for i in range(int(cand.sensor_cols)):
            try:
                b = cand.sensor_col_to_board[i]
            except Exception:
                b = None
            if b is not None:
                recog.append(tok(f"S{i + 1}←{hpref}{int(b)}", int(b), hgroup))
                recog_plain.append(f"S{i + 1}←{hpref}{int(b)}")
            else:
                recog.append(f'<span style="color:{c["error"]};">S{i + 1}←?</span>')
                recog_plain.append(f"S{i + 1}←?")
        if h_unused:
            recog.append(f'<span style="color:{c["muted"]};">{_tr("ui.gesture.result.unused_short")} {format_channel_list(h_unused, hpref)}</span>')
            recog_plain.append(f'{_tr("ui.gesture.result.unused_short")} {format_channel_list(h_unused, hpref)}')
        board_rich_lines.append(f'<b>{_tr("ui.gesture.axis.horizontal")}</b>  {b_rich}')
        board_plain_lines.append(f'{_tr("ui.gesture.axis.horizontal")}: {b_plain}')
        recog_rich_lines.append(f'<b>{_tr("ui.gesture.axis.horizontal")}</b>  {" · ".join(recog)}')
        recog_plain_lines.append(f'{_tr("ui.gesture.axis.horizontal")}: {" · ".join(recog_plain)}')
        # vertical = sensor rows | ZH: 纵向=传感器行
        vres = self.axis_results.get("vertical")
        vgroup = cand.order_vertical_group or (GROUP_COL if cand.axis_swap else GROUP_ROW)
        vpref = "C" if vgroup == GROUP_COL else "R"
        v_unused = cand.unused_cols if vgroup == GROUP_COL else cand.unused_rows
        v_board_src = list(vres.pass_order) if (vres is not None and vres.pass_order) else list(cand.order_vertical)
        if v_board_src:
            vb_rich = " → ".join(tok(f"{vpref}{int(b)}", int(b), vgroup) for b in v_board_src)
            vb_plain = " → ".join(f"{vpref}{int(b)}" for b in v_board_src)
        else:
            vb_rich = vb_plain = _tr("ui.gesture.result.none")
        vrecog: list = []
        vrecog_plain: list = []
        for i in range(int(cand.sensor_rows)):
            try:
                b = cand.sensor_row_to_board[i]
            except Exception:
                b = None
            if b is not None:
                vrecog.append(tok(f"S{i + 1}←{vpref}{int(b)}", int(b), vgroup))
                vrecog_plain.append(f"S{i + 1}←{vpref}{int(b)}")
            else:
                vrecog.append(f'<span style="color:{c["error"]};">S{i + 1}←?</span>')
                vrecog_plain.append(f"S{i + 1}←?")
        if v_unused:
            vrecog.append(f'<span style="color:{c["muted"]};">{_tr("ui.gesture.result.unused_short")} {format_channel_list(v_unused, vpref)}</span>')
            vrecog_plain.append(f'{_tr("ui.gesture.result.unused_short")} {format_channel_list(v_unused, vpref)}')
        board_rich_lines.append(f'<b>{_tr("ui.gesture.axis.vertical")}</b>  {vb_rich}')
        board_plain_lines.append(f'{_tr("ui.gesture.axis.vertical")}: {vb_plain}')
        recog_rich_lines.append(f'<b>{_tr("ui.gesture.axis.vertical")}</b>  {" · ".join(vrecog)}')
        recog_plain_lines.append(f'{_tr("ui.gesture.axis.vertical")}: {" · ".join(vrecog_plain)}')
        return {"board_rich": "<br>".join(board_rich_lines),
                "recog_rich": "<br>".join(recog_rich_lines),
                "board": " ｜ ".join(board_plain_lines),
                "recognized": " ｜ ".join(recog_plain_lines)}

    def _refresh_result(self):
        cand = self.candidate
        if cand is None:
            self.result_card.setVisible(False)
            self._order_plain = {"board": "", "recognized": ""}
            self.row_strip.set_items([])
            self.col_strip.set_items([])
            return
        c = self.colors
        self.result_card.setVisible(self.state not in (STATE_SETUP, STATE_BASELINE))
        texts = self._order_texts()
        self.order_board_label.setText(texts.get("board_rich") or "")
        self.order_recog_label.setText(texts.get("recog_rich") or "")
        self._order_plain = {"board": texts.get("board") or "", "recognized": texts.get("recognized") or ""}
        self.row_strip.set_items(self._chip_items(cand, GROUP_ROW))
        self.col_strip.set_items(self._chip_items(cand, GROUP_COL))
        # summary | ZH: 变化根数 / 轴向 / 状态
        ch = cand.changed or {}
        axis_state = str(cand.axis_state or "undetermined")
        axis_map = {"normal": "ui.gesture.axis_state.normal", "swapped": "ui.gesture.axis_state.swapped",
                    "conflict": "ui.gesture.axis_state.conflict", "ambiguous": "ui.gesture.axis_state.ambiguous",
                    "undetermined": "ui.gesture.axis_state.undetermined"}
        parts = [_tr("ui.gesture.result.changed", total=int(ch.get("total", 0) or 0),
                     rows=int(ch.get("rows", 0) or 0), cols=int(ch.get("cols", 0) or 0)),
                 _tr("ui.gesture.result.axis_state", axis=_tr(axis_map.get(axis_state, "ui.gesture.axis_state.undetermined"))),
                 _tr("ui.gesture.result.status", status=_tr("ui.gesture.status." + str(cand.status)))]
        if cand.manual:
            parts.append(_tr("ui.gesture.result.manual"))
        self.summary_label.setText(" · ".join(parts))
        # manual review | ZH: 仍需人工核对的具体通道
        mr: list = []
        for item in (cand.manual_review or ()):
            label = item.get("board_label") or (("R" if item.get("group") == GROUP_ROW else "C") + str(item.get("board")))
            rs = "，".join(reason_text(str(x)) for x in (item.get("reasons") or []))
            st = str(item.get("status") or "")
            mr.append(f"{label}[{st}" + (f": {rs}" if rs else "") + "]")
        self.review_label.setText(_tr("ui.gesture.result.review", items=", ".join(mr)) if mr else _tr("ui.gesture.result.no_review"))
        self.review_label.setStyleSheet("color:%s;" % (c["warn"] if mr else c["ok"]))
        # unused | ZH: 未接通道及确认
        ur = format_channel_list(cand.unused_rows, "R")
        uc = format_channel_list(cand.unused_cols, "C")
        if not cand.unused_rows and not cand.unused_cols:
            utxt = _tr("ui.gesture.result.unused_none")
            ucolor = c["weak"]
        elif cand.unused_required:
            if cand.unused_confirmed:
                utxt = _tr("ui.gesture.result.unused_confirmed", rows=ur, cols=uc)
                ucolor = c["ok"]
            else:
                utxt = _tr("ui.gesture.result.unused_candidate", rows=ur, cols=uc)
                ucolor = c["warn"]
        else:
            utxt = _tr("ui.gesture.result.unused_known", rows=ur, cols=uc)
            ucolor = c["weak"]
        self.unused_label.setText(utxt)
        self.unused_label.setStyleSheet("color:%s;" % ucolor)
        # axis swap | ZH: 整组轴互换
        self.axis_swap_label.setVisible(bool(cand.axis_swap))
        if cand.axis_swap:
            key = "ui.gesture.result.swap_confirmed" if cand.axis_swap_confirmed else "ui.gesture.result.swap_pending"
            self.axis_swap_label.setText(_tr(key, board_rows=cand.board_rows, board_cols=cand.board_cols,
                                             sensor_rows=cand.sensor_rows, sensor_cols=cand.sensor_cols))
            self.axis_swap_label.setStyleSheet("color:%s;font-weight:600;" % (c["ok"] if cand.axis_swap_confirmed else c["warn"]))
        # check | ZH: 独立核对
        chk = cand.check
        if chk is not None:
            passed = bool(getattr(chk, "passed", False))
            codes = [str(r.get("code") if isinstance(r, dict) else r) for r in (getattr(chk, "reasons", ()) or ())]
            guides = [str(g) for g in (getattr(chk, "guidance", ()) or ())]
            dur = float(getattr(chk, "duration", 0.0) or 0.0)
            tgt = getattr(chk, "target_seconds", None)
            if passed:
                self.check_label.setText(_tr("ui.gesture.result.check_pass", duration=f"{dur:.1f}", target=_fmt_seconds(tgt)))
                self.check_label.setStyleSheet("color:%s;font-weight:600;" % c["ok"])
                cov = getattr(chk, "coverage", {}) or {}
                cov_txt = " · ".join(f"{k}: {int(v.get('detected', 0))}/{int(v.get('total', 0))}" for k, v in cov.items() if isinstance(v, dict))
                self.check_detail_label.setText(_tr("ui.gesture.result.check_detail_pass", coverage=cov_txt or "—"))
                self.check_detail_label.setStyleSheet("color:%s;" % c["weak"])
            else:
                self.check_label.setText(_tr("ui.gesture.result.check_fail"))
                self.check_label.setStyleSheet("color:%s;font-weight:600;" % c["error"])
                self.check_detail_label.setText(_tr("ui.gesture.result.check_detail_fail",
                                                     reasons="；".join(reason_text(x) for x in codes) or "—",
                                                     guidance="；".join(guidance_text(g) for g in guides) or "—"))
                self.check_detail_label.setStyleSheet("color:%s;" % c["error"])
        else:
            self.check_label.setText(_tr("ui.gesture.result.check_missing"))
            self.check_label.setStyleSheet("color:%s;font-weight:600;" % c["warn"])
            self.check_detail_label.setText(_tr("ui.gesture.result.check_missing_detail"))
            self.check_detail_label.setStyleSheet("color:%s;" % c["weak"])
        # alternatives | ZH: 冲突/并列候选保留
        alts = list(cand.alternatives or ())
        if alts:
            desc = []
            for a in alts[:4]:
                try:
                    desc.append(f"{a.get('axis', '')}: {a.get('order', [])}")
                except Exception:
                    desc.append(str(a))
            self.alt_label.setText(_tr("ui.gesture.result.alternatives", count=len(alts), items="；".join(desc)))
            self.alt_label.setStyleSheet("color:%s;font-weight:600;" % c["warn"])
            self.alt_label.setVisible(True)
        else:
            self.alt_label.setText("")
            self.alt_label.setVisible(False)
        # confirmation buttons | ZH: 显式确认按钮
        self.confirm_swap_btn.setVisible(bool(cand.axis_swap))
        self.confirm_swap_btn.setEnabled(bool(cand.axis_swap) and not cand.axis_swap_confirmed)
        self.confirm_swap_btn.setText(_tr("ui.gesture.result.swap_confirmed_btn") if cand.axis_swap_confirmed else _tr("ui.gesture.result.confirm_swap"))
        need_unused = bool(cand.unused_required)
        self.confirm_unused_btn.setVisible(need_unused)
        self.confirm_unused_btn.setEnabled(need_unused and not cand.unused_confirmed)
        self.confirm_unused_btn.setText(_tr("ui.gesture.result.unused_confirmed_btn") if cand.unused_confirmed
                                        else _tr("ui.gesture.result.confirm_unused", rows=format_channel_list(cand.unused_rows, "R"), cols=format_channel_list(cand.unused_cols, "C")))

    def _refresh_controls(self):
        state = self.state
        snap = self.snap
        editing = state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED) and not self._listening
        small = bool(self.small_cb.isChecked())
        known = small and str(self.active_combo.currentData() or "known") == "known"
        self.small_cb.setEnabled(editing)
        self.target_rows_spin.setEnabled(editing and small)
        self.target_cols_spin.setEnabled(editing and small)
        self.active_combo.setEnabled(editing and small)
        self.prefix_btn.setEnabled(editing and known)
        self.rows_edit.setEnabled(editing and known)
        self.cols_edit.setEnabled(editing and known)
        self.rate_spin.setEnabled(editing)
        self.rec_rate_btn.setEnabled(editing)
        locked = str(snap.get("locked_reason") or "")
        busy = bool(snap.get("session_active")) or str(snap.get("state") or "idle") not in ("idle",)
        can_reuse = bool(snap.get("can_reuse"))
        self.start_btn.setEnabled(editing and not busy and not locked and bool(snap.get("available", True)))
        self.reuse_btn.setEnabled(editing and can_reuse and not locked)
        self.reuse_btn.setVisible(bool(can_reuse) or (busy and editing))
        active = state in (STATE_BASELINE, STATE_SWIPE_H, STATE_SWIPE_V, STATE_CHECK)
        self.restart_baseline_btn.setEnabled(active and self.recognizer is not None)
        self.restart_baseline_btn.setVisible(active)
        can_retry = state == STATE_RESULT and self.recognizer is not None
        for w in (self.retry_h_btn, self.retry_v_btn, self.reverse_cb):
            w.setEnabled(can_retry)
        can_redo = bool(state == STATE_RESULT and self.candidate is not None and self.candidate.training_ok
                        and self.candidate.mapping_complete and not self.candidate.has_conflict)
        self.redo_check_btn.setEnabled(can_redo)
        has_runs = bool(self.last_runs)
        self.replay_combo.setEnabled(has_runs and state in (STATE_RESULT, STATE_APPLIED))
        self.replay_btn.setEnabled(has_runs and state in (STATE_RESULT, STATE_APPLIED))
        manual_ok = bool(state == STATE_RESULT or (active and self.recognizer is not None
                                                   and self.recognizer.baseline_status().get("ok")))
        self.manual_btn.setEnabled(manual_ok)
        can_apply = self._can_apply()
        self.save_preset_btn.setEnabled(can_apply)
        self.apply_btn.setEnabled(can_apply)
        self.cancel_btn.setEnabled(state not in (STATE_APPLIED,))
        self.back_btn.setEnabled(True)
        self.result_card.setVisible(self.candidate is not None and state not in (STATE_SETUP, STATE_BASELINE))
        self.prompt_card.setVisible(True)
        # ZH: 识别进行中/结果阶段折叠设置卡片，给指引与结果留出空间；取消/中止/应用后恢复可重新开始。
        # EN: Collapse setup while capturing/showing results to leave room for guidance/result; restore it
        # after cancel/abort/apply so a new round can start.
        self.setup_card.setVisible(state in (STATE_SETUP, STATE_CANCELLED, STATE_ABORTED, STATE_APPLIED))

    def _refresh_all(self):
        self._update_setup_hints()
        self._refresh_header()
        self._refresh_stepper()
        self._refresh_prompt()
        self._refresh_result()
        self._refresh_controls()

    def _set_state(self, new_state: str):
        if new_state == self.state:
            self._refresh_stepper()
            self._refresh_prompt()
            return
        self.state = new_state
        self.state_changed.emit(new_state)
        self._refresh_stepper()
        self._refresh_header()
        self._refresh_prompt()
        self._refresh_controls()

    def _update_live(self):
        rec = self.recognizer
        if rec is None:
            if self.state == STATE_BASELINE:
                self.live_label.setText(_tr("ui.gesture.live.waiting_first"))
            self._refresh_prompt()
            return
        bs = rec.baseline_status()
        if self.state == STATE_BASELINE:
            self._refresh_prompt()
            return
        self._refresh_prompt()

    # ------------------------------------------------------------------ public summary
    def result_summary(self) -> dict:
        cand = self.candidate
        return {
            "state": self.state, "owns_session": bool(self.owns_session), "owned_sid": self.owned_sid,
            "binding": dict(self.binding) if self.binding else None, "listening": bool(self._listening),
            "auto_applicable": bool(cand.auto_applicable) if cand is not None else False,
            "check_passed": bool(self.check_result.passed) if self.check_result is not None else (bool(cand.check_passed) if cand is not None else False),
            "candidate": cand.to_dict() if cand is not None else None,
            "orders": dict(self._order_plain),
            "row_chips": self.row_strip.texts(), "row_kinds": self.row_strip.kinds(),
            "col_chips": self.col_strip.texts(), "col_kinds": self.col_strip.kinds(),
            "apply_block_reason": self._apply_block_reason(),
            "prompt": self.prompt_label.text(), "live": self.live_label.text(),
            "warn": self.warn_label.text(), "message": self.msg_label.text(), "level": self._last_level,
            "last_stop": dict(self._last_stop), "last_applied": dict(self._last_applied),
            "replay": self.replay_state(), "guide_mode": self.guide.mode, "guide_progress": self.guide.progress,
            "step": self.guide.mode, "stepper": [lab.text() for lab in self.step_labels],
            "last_abort": dict(getattr(self, "last_abort", {}) or {}), "target": [self.target_rows, self.target_cols],
            "board": [self.board_rows, self.board_cols], "policy": self.policy.to_dict() if self.policy is not None else None,
        }


# ---------------------------------------------------------------------------
# Dialog wrapper | ZH: 对话框外壳（模态/非模态均可）
# ---------------------------------------------------------------------------
class GestureWizardDialog(QDialog):
    """ZH: 划线识别向导弹窗；取消/关闭保留原接线并停止向导自己的临时会话，应用成功才接受。
    EN: Swipe wiring wizard dialog; cancel/close keeps the existing wiring and stops the wizard-owned
    temporary session; only a successful apply accepts the dialog."""

    def __init__(self, host: Optional[GestureHost] = None, *, parent=None, modal: bool = True, **panel_kwargs):
        super().__init__(parent)
        self.setWindowTitle(_tr("ui.gesture.title"))
        self.setModal(bool(modal))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.panel = GestureWizardPanel(host, parent=self, **panel_kwargs)
        lay.addWidget(self.panel)
        self.result_payload: Optional[dict] = None
        self._closed = False
        self.panel.applied.connect(self._on_applied)
        self.panel.cancelled.connect(self._on_cancelled)
        self.resize(1100, 780)

    def configure_target(self, target_rows: Optional[int] = None, target_cols: Optional[int] = None,
                         known_rows=None, known_cols=None, active_mode: Optional[str] = None) -> dict:
        "ZH: 配置目标尺寸/已知通道集合（委托 GestureWizardPanel.configure_target）。 EN: Configure target size/known channel sets (delegates to GestureWizardPanel.configure_target)."""
        return self.panel.configure_target(target_rows=target_rows, target_cols=target_cols,
                                           known_rows=known_rows, known_cols=known_cols, active_mode=active_mode)

    def target_config(self) -> dict:
        return self.panel.target_config()

    def _on_applied(self, payload: dict):
        self.result_payload = dict(payload)
        self._closed = True
        self.accept()

    def _on_cancelled(self):
        if self.isVisible():
            self._closed = True
            self.reject()

    def closeEvent(self, event):  # noqa: N802 - Qt API
        if self.panel.state not in (STATE_CANCELLED, STATE_APPLIED, STATE_ABORTED):
            self.panel.cancel()
        if not self._closed:
            # ZH: 中止后关闭也要发出 QDialog.finished，宿主才能清理 _gesture_dialog。
            # EN: Closing after an abort must still emit QDialog.finished so the host can clean up.
            self._closed = True
            self.reject()
        event.accept()


def open_gesture_wizard(host: Optional[GestureHost] = None, parent=None, **kwargs) -> GestureWizardDialog:
    """ZH: 创建划线识别向导弹窗（不自动 show；由调用方 exec/show）。可传 target_rows/target_cols/known_rows/known_cols/active_mode
    预选小阵列目标与已知通道集合（P1/13），或用 dialog.configure_target(...)。
    EN: Create the swipe wiring wizard dialog (not shown automatically; caller invokes exec/show).  Optional
    target_rows/target_cols/known_rows/known_cols/active_mode preselect the small-array target and known channel
    sets (P1/13), or call dialog.configure_target(...) later."""
    return GestureWizardDialog(host, parent=parent, **kwargs)


__all__ = [
    "COLORS", "GestureHost", "EngineGestureHost", "GestureGuideWidget", "ChannelChipGrid",
    "ManualMappingDialog", "GestureWizardPanel", "GestureWizardDialog", "open_gesture_wizard",
    "parse_channel_list", "format_channel_list", "unused_of", "validate_sensor_target",
    "reason_text", "guidance_text", "STATE_SETUP", "STATE_BASELINE", "STATE_SWIPE_H", "STATE_SWIPE_V",
    "STATE_CHECK", "STATE_RESULT", "STATE_APPLIED", "STATE_CANCELLED", "STATE_ABORTED",
]
