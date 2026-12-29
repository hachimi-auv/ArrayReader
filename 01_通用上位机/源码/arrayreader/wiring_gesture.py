"""ZH: 10B 划线自动识别接线——纯算法、确定性手势模拟与证据统计（无 Qt / 无 UI 依赖）。
本模块只接收逐帧 R16 原始码（经项目 r16 查表解码）；算法不接触真值、GUI 刷新缓存
（latest_codes / recent 600）或用户映射。候选映射仅描述板端通道与用户约定方向的
相对排列，绝不推断 FPC 绝对脚号。

EN: 10B swipe-based wiring recognition - pure algorithm, deterministic gesture simulator
and evidence statistics (no Qt / no UI dependency).  Only per-frame raw R16 codes are
consumed (decoded through the project r16 lookup tables); the algorithm never sees the
simulator truth, GUI caches (latest_codes / recent 600) or user mappings.  A candidate
mapping only describes the relative order between board channels and the user's agreed
array direction; it never infers absolute FPC pin numbers.
"""
from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Optional, Sequence

import numpy as np

from . import r16
from .protocol import delta32

# ---------------------------------------------------------------------------
# Stable ASCII codes (translation is a UI concern; IDs never depend on language)
# ZH: 稳定 ASCII 代码（翻译属于界面层；这些 ID 不随语言变化）
# ---------------------------------------------------------------------------
DIR_FWD = 1
DIR_REV = 2

GROUP_ROW = "row"
GROUP_COL = "col"
AXIS_HORIZONTAL = "horizontal"
AXIS_VERTICAL = "vertical"
AXIS_CHECK = "check"
KIND_TRAINING = "training"
KIND_CHECK = "check"

STATUS_CONFIRMED = "confirmed"
STATUS_REVIEW = "review"
STATUS_MISSING = "missing"
STATUS_REJECTED = "rejected"

MODE_OK = 0
MODE_OVER = 1
MODE_BAD = 2

# ZH: 硬阻断项——即便反向重划一致也不能据此宣称证据充分。
# EN: Hard blockers - agreeing reverse runs cannot make these sufficient.
HARD_BLOCKERS = frozenset({
    "axis_ambiguous", "axis_undetermined", "axis_conflict", "missing_channels",
    "spacing", "too_fast", "synchronized", "rigid_short", "local_gap", "queue_overflow",
    "run_too_long", "bad_frame", "multiple_contacts", "backtrack", "merge_conflict",
    "candidate_incomplete", "candidate_conflict", "mapping_incomplete", "extra_channels",
})

ALL_REASON_CODES = (
    "not_detected", "weak", "noise", "samples", "spacing", "synchronized", "rigid_short",
    "crosstalk", "peak", "width", "endpoint", "continuity", "local_gap", "dropped_frames",
    "duplicates", "too_fast", "ambiguous_order", "axis_ambiguous", "axis_undetermined",
    "wrong_axis", "axis_conflict", "multiple_contacts", "backtrack", "missing_channels",
    "queue_overflow", "run_too_long", "bad_frame", "merge_conflict", "candidate_incomplete",
    "candidate_conflict", "axis_swap_unconfirmed", "check_required", "check_failed",
    "check_not_independent", "check_too_fast", "check_coverage", "check_order",
    "check_endpoint", "check_corner", "check_continuity", "check_hot_direction",
    "check_hot_jump", "check_local_gap", "check_axis_reversed", "check_spacing",
    "baseline_bad_lines", "baseline_jitter", "baseline_unstable",
    "baseline_pressure_suspect", "baseline_too_short", "baseline_frames",
    "baseline_over_range", "not_ready", "invalid_shape", "foreign_device",
    "foreign_session", "stale_seq", "duplicate_seq", "timestamp_anomaly",
    "needs_manual_review", "extra_channels", "unused_unconfirmed", "unused_or_unresponsive",
    "unexpected_response", "size_provisional", "unused_ambiguity", "check_extra",
)


def direction_code(value) -> int:
    "ZH: 归一化方向：0/1/'FWD' -> 1，2/'REV' -> 2。 EN: Normalize direction: 0/1/'FWD' -> 1, 2/'REV' -> 2."
    if isinstance(value, str):
        text = value.strip().upper()
        if text in ("REV", "2", "REVERSE"):
            return DIR_REV
        return DIR_FWD
    try:
        return DIR_REV if int(value) == 2 else DIR_FWD
    except Exception:
        return DIR_FWD


def direction_name(code) -> str:
    "ZH: 方向显示名。 EN: Direction display name."
    return "REV" if direction_code(code) == DIR_REV else "FWD"


def _finite(value, default: float = 0.0) -> float:
    try:
        f = float(value)
    except Exception:
        return default
    return f if math.isfinite(f) else default


def _jnum(value, digits: int = 6):
    "ZH: 把 numpy / NaN 值转成 JSON 安全的数字。 EN: Convert numpy / NaN values into JSON-safe numbers."
    if isinstance(value, (np.floating, float)):
        f = float(value)
        if not math.isfinite(f):
            return None
        return round(f, digits)
    if isinstance(value, (np.integer, int)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    return value


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GestureConfig:
    """ZH: 算法阈值集中处；初版经验值来自 10B 需求与简化模型试验，不是产品标定参数。
    EN: Central algorithm thresholds; initial empirical values come from the 10B
    requirement and simplified-model trials, not calibrated product parameters."""

    # guidance | ZH: 指引
    frames_per_line: float = 4.0
    min_swipe_seconds: float = 2.0
    baseline_min_seconds: float = 1.0
    baseline_min_frames: int = 10
    baseline_max_frames: int = 2400
    release_confirm_seconds: float = 0.05
    release_min_frames: int = 2
    release_max_frames: int = 6
    onset_activity: float = 2.0
    release_activity: float = 1.0
    await_timeout_seconds: float = 25.0
    max_run_frames: int = 20000
    max_run_seconds: float = 75.0
    queue_capacity: int = 256

    # baseline | ZH: 基线
    baseline_min_valid_fraction: float = 0.5
    baseline_bad_cell_limit: float = 0.15
    baseline_jitter_median_ratio: float = 0.12
    baseline_jitter_cell_ratio: float = 0.20
    baseline_jitter_cell_fraction: float = 0.25
    baseline_drift_sigmas: float = 8.0
    baseline_drift_ratio: float = 0.08
    baseline_unstable_fraction: float = 0.10
    baseline_pressure_sigmas: float = 4.5
    baseline_pressure_floor: float = 0.60
    over_range_noise: float = 2.0e-8
    line_gate_factor: float = 3.0
    line_gate_floor: float = 1.0e-7
    detect_snr: float = 6.0
    top_k: int = 3
    cell_gate_floor: float = 5.0e-8
    outlier_cap_floor: float = 0.005
    outlier_cap_factor: float = 50.0

    # analysis | ZH: 识别分析
    peak_fraction: float = 0.45
    min_spacing_frames: float = 1.5
    tie_frames: float = 0.35
    synchronized_frames: float = 0.35
    synchronized_correlation: float = 0.98
    rigid_short_correlation: float = 0.999
    min_active_frames: int = 3
    min_contact_frames: int = 4
    too_fast_factor: float = 0.65
    min_frames_per_line: float = 2.0
    max_width_ratio: float = 0.85
    max_eff_width_ratio: float = 0.30
    endpoint_tolerance_frames: float = 1.5
    axis_min_coverage: float = 0.75
    axis_min_spread: float = 0.35
    axis_spread_ratio: float = 1.7
    axis_spread_delta: float = 0.12
    max_local_gap_frames: float = 2.5
    hot_count_threshold: int = 4
    hot_count_fraction: float = 0.35
    multi_contact_frame_fraction: float = 0.35
    check_hot_jump_min: int = 3
    check_hot_jump_factor: float = 2.5
    check_backward_allow_fraction: float = 0.04
    check_backward_allow_min: int = 2
    min_version: int = 1


DEFAULT_CONFIG = GestureConfig()


# ---------------------------------------------------------------------------
# Guidance | ZH: 帧率指引（纯函数，便于界面与证据共用）
# ---------------------------------------------------------------------------
def effective_rate_hz(times: Sequence[float]) -> float:
    "ZH: 由有效实收完整帧时间（秒）估算实收帧率；少于 2 帧或时间跨度为 0 时返回 0。 EN: Effective received full-frame rate from timestamps in seconds; 0 if fewer than 2 frames or zero span."
    arr = [float(t) for t in times if isinstance(t, (int, float)) and math.isfinite(float(t))]
    if len(arr) < 2:
        return 0.0
    span = arr[-1] - arr[0]
    if span <= 0:
        return 0.0
    return (len(arr) - 1) / span


def recommended_swipe_seconds(lines: int, rate_hz: float, config: Optional[GestureConfig] = None) -> Optional[int]:
    """ZH: 单方向建议用时 = ceil(max(2 s, 4 × 线数 / 实收 Hz))。例：12@100→2，12@10→5，32@10→13。
    EN: Suggested single-direction duration = ceil(max(2 s, 4 * lines / received Hz)).
    Examples: 12@100 -> 2, 12@10 -> 5, 32@10 -> 13."""
    cfg = config or DEFAULT_CONFIG
    rate = _finite(rate_hz)
    if rate <= 0 or not isinstance(lines, (int, np.integer)) or int(lines) <= 0:
        return None
    return int(math.ceil(max(cfg.min_swipe_seconds, cfg.frames_per_line * int(lines) / rate)))


def recommended_check_seconds(rows: int, cols: int, rate_hz: float, config: Optional[GestureConfig] = None) -> Optional[int]:
    "ZH: 非对称 L 形核对路径建议用时（覆盖行+列全部线）。 EN: Suggested duration for the asymmetric L-shaped verification path (covers all rows and cols)."
    cfg = config or DEFAULT_CONFIG
    rate = _finite(rate_hz)
    if rate <= 0 or int(rows) <= 0 or int(cols) <= 0:
        return None
    return int(math.ceil(max(cfg.min_swipe_seconds, cfg.frames_per_line * (int(rows) + int(cols)) / rate)))


# ---------------------------------------------------------------------------
# Frame input / queue / engine adapter
# ---------------------------------------------------------------------------
@dataclass
class GestureFrame:
    """ZH: 一帧完整矩阵原始数据；codes 是 R16 uint16（已按板端逻辑坐标行优先排列）。
    EN: One complete raw matrix frame; codes are R16 uint16 in board logical row-major order."""

    codes: np.ndarray
    rows: int
    cols: int
    seq: int = 0
    device_us: int = 0
    recv_mono: float = 0.0
    recv_wall: float = 0.0
    board_key: str = ""
    generation: int = 0
    sid: int = 0
    direction: int = DIR_FWD
    source: str = ""

    def __post_init__(self):
        arr = np.asarray(self.codes)
        if arr.dtype != np.uint16:
            arr = arr.astype(np.uint16, copy=False)
        self.codes = arr.reshape(-1)
        self.rows = int(self.rows)
        self.cols = int(self.cols)
        self.seq = int(self.seq) & 0xFFFFFFFF
        self.device_us = int(self.device_us) & 0xFFFFFFFF
        self.recv_mono = float(self.recv_mono)
        self.recv_wall = float(self.recv_wall)
        self.board_key = str(self.board_key or "")
        self.generation = int(self.generation)
        self.sid = int(self.sid)
        self.direction = direction_code(self.direction)
        self.source = str(self.source or "")

    @property
    def direction_name(self) -> str:
        return direction_name(self.direction)

    def shape_ok(self) -> bool:
        return self.rows > 0 and self.cols > 0 and self.codes.size == self.rows * self.cols


def gesture_frame_from_engine(board, session, codes, frame, now_mono: float, wall: float, *,
                              source: Optional[str] = None) -> Optional[GestureFrame]:
    """ZH: 供 Engine.add_data_listener 回调使用的适配器：回调签名为
    cb(board, session, codes, frame, now_mono, wall)。仅读取原始 DATA 字段，
    绕过用户映射与视图旋转，不访问 latest_codes / recent。

    EN: Adapter for Engine.add_data_listener callbacks whose signature is
    cb(board, session, codes, frame, now_mono, wall).  It only reads raw DATA fields,
    bypasses user mappings and view rotation and never touches latest_codes / recent.
    """
    try:
        info = getattr(board, "info", None)
        rows = int(getattr(info, "rows", 0) or getattr(board, "rows", 0) or 0)
        cols = int(getattr(info, "cols", 0) or getattr(board, "cols", 0) or 0)
        codes_arr = np.asarray(codes, dtype=np.uint16).reshape(-1)
        if rows <= 0 or cols <= 0 or codes_arr.size != rows * cols:
            return None
        fr = getattr(session, "frames", None)
        return GestureFrame(
            codes=codes_arr.copy(), rows=rows, cols=cols,
            seq=int(getattr(frame, "seq", 0) or 0),
            device_us=int(getattr(frame, "us", 0) or 0),
            recv_mono=float(now_mono), recv_wall=float(wall),
            board_key=str(getattr(board, "key", "") or ""),
            generation=int(getattr(session, "owner_generation", 0) or 0),
            sid=int(getattr(session, "sid", getattr(frame, "sid", 0)) or 0),
            direction=direction_code(getattr(session, "direction", DIR_FWD)),
            source=str(source if source is not None else (getattr(board, "source", "") or "")),
        )
    except Exception:
        return None


def make_frame(codes, *, rows: int, cols: int, seq: int = 0, device_us: int = 0,
               recv_mono: float = 0.0, recv_wall: float = 0.0, board_key: str = "",
               generation: int = 0, sid: int = 0, direction: int = DIR_FWD,
               source: str = "") -> GestureFrame:
    "ZH: 构造 GestureFrame 的便捷函数。 EN: Convenience constructor for GestureFrame."
    return GestureFrame(codes=np.asarray(codes, dtype=np.uint16), rows=rows, cols=cols,
                        seq=seq, device_us=device_us, recv_mono=recv_mono, recv_wall=recv_wall,
                        board_key=board_key, generation=generation, sid=sid,
                        direction=direction, source=source)


class FrameQueue:
    """ZH: 线程安全的有界帧队列；满时丢弃新帧并报告溢出（绝不静默丢弃）。
    EN: Thread-safe bounded frame queue; when full it drops the newest frame and reports
    the overflow (never drops silently)."""

    def __init__(self, capacity: int = 256):
        self.capacity = max(1, int(capacity))
        self._q: deque = deque()
        self._lock = threading.Lock()
        self.total_in = 0
        self.total_out = 0
        self.dropped_overflow = 0
        self.overflow_events = 0
        self.max_depth = 0

    def push(self, item) -> bool:
        "ZH: 入队；返回 False 表示因队列满被丢弃。 EN: Enqueue; returns False when dropped because full."
        with self._lock:
            self.total_in += 1
            if len(self._q) >= self.capacity:
                self.dropped_overflow += 1
                self.overflow_events += 1
                return False
            self._q.append(item)
            if len(self._q) > self.max_depth:
                self.max_depth = len(self._q)
            return True

    def pop(self):
        with self._lock:
            if not self._q:
                return None
            item = self._q.popleft()
            self.total_out += 1
            return item

    def drain(self, limit: Optional[int] = None) -> list:
        out = []
        with self._lock:
            while self._q and (limit is None or len(out) < limit):
                out.append(self._q.popleft())
                self.total_out += 1
        return out

    def clear(self) -> int:
        with self._lock:
            n = len(self._q)
            self._q.clear()
            return n

    def __len__(self) -> int:
        with self._lock:
            return len(self._q)

    def snapshot(self) -> dict:
        with self._lock:
            depth = len(self._q)
        return {"capacity": self.capacity, "depth": depth, "total_in": self.total_in,
                "total_out": self.total_out, "dropped_overflow": self.dropped_overflow,
                "overflow_events": self.overflow_events, "max_depth": self.max_depth}


# ---------------------------------------------------------------------------
# R16 encoding / decoding helpers | ZH: R16 编解码辅助
# ---------------------------------------------------------------------------
_LUT_VALID = r16.R16_LUT[: r16.MAX_CODE + 1]


def encode_ohms_array(ohms) -> np.ndarray:
    """ZH: 最近 R16 码编码；>100 MΩ 编成 OVER_RANGE，NaN/负数编成 INVALID，
    绝不把无效/超量程压成 0 Ω。 EN: Nearest-code R16 encoding; >100 MOhm becomes
    OVER_RANGE and NaN/negative becomes INVALID; invalid/over-range never collapse to 0 ohm."""
    arr = np.asarray(ohms, dtype=np.float64)
    out = np.full(arr.shape, r16.INVALID, dtype=np.uint16)
    finite = np.isfinite(arr)
    over = finite & (arr > r16.MAX_OHMS)
    pos = finite & (arr >= 0.0) & ~over
    out[over] = r16.OVER_RANGE
    if np.any(pos):
        vals = np.clip(arr[pos], 0.0, r16.MAX_OHMS)
        idx = np.searchsorted(_LUT_VALID, vals)
        idx = np.clip(idx, 1, len(_LUT_VALID) - 1)
        lo = idx - 1
        choose_hi = np.abs(_LUT_VALID[idx] - vals) <= np.abs(vals - _LUT_VALID[lo])
        out[pos] = np.where(choose_hi, idx, lo).astype(np.uint16)
    return out


def _frame_clock(frames: Sequence[GestureFrame]) -> tuple[np.ndarray, np.ndarray, str, dict]:
    """ZH: 拆出设备时钟（uint32 回绕展开）与接收单调时钟，返回选定的相对时间（秒）。
    EN: Unwrap the device clock (uint32 wraparound) and the receive monotonic clock and
    return the selected relative times in seconds."""
    n = len(frames)
    dev = np.zeros(n, dtype=np.float64)
    recv = np.zeros(n, dtype=np.float64)
    if n == 0:
        return dev, recv, "none", {"us_backwards": 0, "recv_backwards": 0, "source": "none"}
    prev_raw = int(frames[0].device_us) & 0xFFFFFFFF
    acc = 0
    us_back = 0
    recv_back = 0
    r0 = float(frames[0].recv_mono)
    prev_recv = r0
    for i in range(1, n):
        raw = int(frames[i].device_us) & 0xFFFFFFFF
        d = delta32(raw, prev_raw)
        if d >= 0x80000000:
            us_back += 1
            d = 0
        acc += d
        dev[i] = acc / 1e6
        prev_raw = raw
        r = float(frames[i].recv_mono)
        if r < prev_recv - 1e-9:
            recv_back += 1
            r = prev_recv
        prev_recv = r
        recv[i] = r - r0
    dev_span = dev[-1] - dev[0]
    recv_span = recv[-1] - recv[0]
    if dev_span > 0 and (recv_span <= 0 or 0.2 <= (dev_span / recv_span) <= 5.0):
        source = "device_us"
        times = dev
    elif recv_span > 0:
        source = "recv_mono"
        times = recv
    else:
        source = "device_us"
        times = dev
    return times, recv, source, {"us_backwards": us_back, "recv_backwards": recv_back, "source": source}


def _select_run_times(t_dev: Sequence[float], t_recv: Sequence[float]) -> tuple[np.ndarray, str]:
    "ZH: 为一次划动选择时间基准（设备时钟优先，异常时退回接收单调时钟）。 EN: Choose the timebase for a run (device clock preferred; fall back to receive monotonic when anomalous)."
    dev = np.asarray(t_dev, dtype=np.float64)
    recv = np.asarray(t_recv, dtype=np.float64)
    if dev.size == 0:
        return dev, "none"
    dev_span = float(dev[-1] - dev[0])
    recv_span = float(recv[-1] - recv[0])
    if dev_span > 0 and (recv_span <= 0 or 0.2 <= (dev_span / recv_span) <= 5.0):
        return dev, "device_us"
    if recv_span > 0:
        return recv, "recv_mono"
    return dev, "device_us"


# ---------------------------------------------------------------------------
# Connection policy: full board vs small sensor on larger board | ZH: 连接策略（整板或大板接小阵列）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ConnectionPolicy:
    """ZH: 识别会话的连接策略：板端原始尺寸、目标传感器尺寸（用户坐标系；None=未知）以及
    已确认连接的行/列集合（1 基板端通道；None=未知，需要从划动中检测并请用户确认未接）。
    支持 12×12 板接 9×9 等小阵列：未接通道不参与基线、轴判定与映射；检测结果必须显式
    报告未接/多余/不足，绝不静默取最强 N 根。
    EN: Connection policy for a recognition session: raw board size, target sensor size
    (user frame; None = unknown) and confirmed connected row/col sets (1-based board
    channels; None = unknown, so the active set must be detected from swipes and the unused
    channels confirmed by the user).  Supports a small array such as 9x9 on a 12x12 board:
    unused channels stay out of baseline, axis decisions and mappings; detected unused /
    extra / missing channels are always reported and the strongest N are never silently
    chosen."""

    board_rows: int
    board_cols: int
    target_rows: Optional[int] = None
    target_cols: Optional[int] = None
    connected_rows: Optional[tuple] = None
    connected_cols: Optional[tuple] = None
    unused_confirmed: bool = False
    full_board: bool = False

    def known_for(self, group: str):
        "ZH: 该组已知连接通道；未知返回 None。 EN: Known connected channels for a group; None when unknown."
        return self.connected_rows if group == GROUP_ROW else self.connected_cols

    def target_for_run(self, axis: str) -> Optional[int]:
        "ZH: 该方向划动实际跨过的传感器线数：横向=传感器列数，纵向=传感器行数；只给已知连接集合时按集合长度。 EN: Sensor lines actually crossed by a run: horizontal = sensor columns, vertical = sensor rows; with only known connected sets their lengths are used."
        if axis == AXIS_HORIZONTAL:
            if self.target_cols is not None:
                return self.target_cols
            return None if self.connected_cols is None else len(self.connected_cols)
        if axis == AXIS_VERTICAL:
            if self.target_rows is not None:
                return self.target_rows
            return None if self.connected_rows is None else len(self.connected_rows)
        if self.target_rows is None or self.target_cols is None:
            if self.connected_rows is not None and self.connected_cols is not None:
                return len(self.connected_rows) + len(self.connected_cols)
            return None
        return self.target_rows + self.target_cols

    def mask_rows(self):
        return None if self.connected_rows is None else np.isin(np.arange(1, self.board_rows + 1), self.connected_rows)

    def mask_cols(self):
        return None if self.connected_cols is None else np.isin(np.arange(1, self.board_cols + 1), self.connected_cols)

    def to_dict(self) -> dict:
        return {"board_rows": self.board_rows, "board_cols": self.board_cols,
                "target_rows": self.target_rows, "target_cols": self.target_cols,
                "connected_rows": None if self.connected_rows is None else list(self.connected_rows),
                "connected_cols": None if self.connected_cols is None else list(self.connected_cols),
                "unused_confirmed": self.unused_confirmed, "full_board": self.full_board,
                "sensor_known": (self.target_rows is not None and self.target_cols is not None)
                or (self.connected_rows is not None and self.connected_cols is not None),
                "active_set_known": self.connected_rows is not None and self.connected_cols is not None}


def build_connection_policy(rows: int, cols: int, *, target_rows: Optional[int] = None,
                            target_cols: Optional[int] = None, connected_rows=None,
                            connected_cols=None, unused_confirmed: bool = False) -> ConnectionPolicy:
    """ZH: 归一化连接策略。缺省（未给目标尺寸/连接集合）按整板全连接处理，保持旧 12×12
    行为；只给目标尺寸（如 9×9）表示“连接集合未知”，需从划线检测并确认未接；只给连接
    集合表示“已知集合”，未接通道由补集确定且无需再确认；两者都给则校验数量一致。
    EN: Normalize a connection policy.  Default (no target / no connected sets) means a fully
    connected board and keeps legacy 12x12 behaviour; target size only (e.g. 9x9) means the
    connected set is unknown and must be detected and its unused channels confirmed; connected
    sets only mean a known set (unused = complement, no further confirmation); both are
    validated against each other."""
    rows, cols = int(rows), int(cols)
    tr = None if target_rows is None else int(target_rows)
    tc = None if target_cols is None else int(target_cols)
    if (tr is not None and tr <= 0) or (tc is not None and tc <= 0):
        raise ValueError("target dimensions must be positive")
    if (tr is None) != (tc is None):
        raise ValueError("target_rows and target_cols must be given together or both omitted")
    cr = None if connected_rows is None else tuple(sorted(int(v) for v in connected_rows))
    cc = None if connected_cols is None else tuple(sorted(int(v) for v in connected_cols))
    if (cr is None) != (cc is None):
        raise ValueError("connected_rows and connected_cols must be given together")
    for v in (cr or ()):
        if not (1 <= v <= rows):
            raise ValueError("connected_rows out of range")
    for v in (cc or ()):
        if not (1 <= v <= cols):
            raise ValueError("connected_cols out of range")
    if cr is not None and (len(set(cr)) != len(cr) or len(set(cc)) != len(cc)):
        raise ValueError("connected sets must not contain duplicates")
    # default full board | ZH: 缺省整板
    if cr is None and tr is None and tc is None:
        return ConnectionPolicy(board_rows=rows, board_cols=cols, target_rows=rows, target_cols=cols,
                                connected_rows=tuple(range(1, rows + 1)),
                                connected_cols=tuple(range(1, cols + 1)),
                                unused_confirmed=True, full_board=True)
    if cr is None:
        if tr is not None:
            # full board when target covers every board channel in either orientation
            if (tr == rows and tc == cols) or (tr == cols and tc == rows):
                return ConnectionPolicy(board_rows=rows, board_cols=cols, target_rows=tr, target_cols=tc,
                                        connected_rows=tuple(range(1, rows + 1)),
                                        connected_cols=tuple(range(1, cols + 1)),
                                        unused_confirmed=True, full_board=True)
            if max(tr, tc) > max(rows, cols):
                raise ValueError("target size exceeds board capacity")
            if not ((tr <= rows and tc <= cols) or (tr <= cols and tc <= rows)):
                raise ValueError("target size does not fit the board in either axis orientation")
        return ConnectionPolicy(board_rows=rows, board_cols=cols, target_rows=tr, target_cols=tc,
                                connected_rows=None, connected_cols=None,
                                unused_confirmed=bool(unused_confirmed), full_board=False)
    # known connected sets | ZH: 已知连接集合
    nr, nc = len(cr), len(cc)
    if tr is not None:
        normal_ok = (tr == nr and tc == nc)
        swapped_ok = (tr == nc and tc == nr)
        if not (normal_ok or swapped_ok):
            raise ValueError("target size is incompatible with the known connected channel counts")
    return ConnectionPolicy(board_rows=rows, board_cols=cols, target_rows=tr, target_cols=tc,
                            connected_rows=cr, connected_cols=cc,
                            unused_confirmed=True, full_board=(nr == rows and nc == cols))


# ---------------------------------------------------------------------------
# Baseline | ZH: 未按压基线
# ---------------------------------------------------------------------------

def _topk_sum(arr: np.ndarray, axis: int, k: int) -> np.ndarray:
    "ZH: 沿 axis 取最大的 k 个值求和（保留多根线同时受压的信息）。 EN: Sum the k largest values along axis (keeps information when several points are pressed at once)."
    k = max(0, min(int(k), arr.shape[axis]))
    if k <= 0:
        shape = list(arr.shape)
        shape.pop(axis)
        return np.zeros(shape, dtype=np.float64)
    part = np.partition(arr, arr.shape[axis] - k, axis=axis)
    sl = [slice(None)] * arr.ndim
    sl[axis] = slice(arr.shape[axis] - k, arr.shape[axis])
    return part[tuple(sl)].sum(axis=axis)


def _line_noise_from_cells(noise: np.ndarray, axis: int, top_k: int) -> np.ndarray:
    "ZH: 每行/列线噪声（取该线噪声最大的 top_k 个点平方和开方）。 EN: Per-line noise (root sum of squares of the top_k cell noises on that line)."
    arr = np.where(np.isfinite(noise), noise, 0.0)
    k = max(1, min(int(top_k), arr.shape[axis]))
    part = np.partition(arr, arr.shape[axis] - k, axis=axis)
    sl = [slice(None)] * arr.ndim
    sl[axis] = slice(arr.shape[axis] - k, arr.shape[axis])
    return np.sqrt((part[tuple(sl)] ** 2).sum(axis=axis))


def _lines_with(mask: np.ndarray, thr: int = 1) -> tuple[list[int], list[int]]:
    "ZH: 返回 mask 中计数超过 thr 的行、列（一基）。 EN: Return rows and cols (1-based) whose count in mask exceeds thr."
    rc = mask.sum(axis=1)
    cc = mask.sum(axis=0)
    return [int(i) + 1 for i in np.where(rc > thr)[0]], [int(j) + 1 for j in np.where(cc > thr)[0]]


@dataclass
class BaselineModel:
    rows: int
    cols: int
    g0: np.ndarray            # (R,C) OK: median conductance; OVER: 0; BAD: NaN | ZH: 电导基线
    g_upper: np.ndarray       # (R,C) upper bound of unknown high-R baseline conductance
    mode: np.ndarray          # uint8 MODE_*
    noise: np.ndarray         # (R,C) robust conductance noise (inf for BAD)
    cell_gate: np.ndarray     # (R,C) per-cell noise gate (inf for BAD)
    row_line_noise: np.ndarray
    col_line_noise: np.ndarray
    row_gate: np.ndarray
    col_gate: np.ndarray
    frame_dt: float = 0.0
    median_g0: float = 0.0
    cap_abs: float = 0.005
    frames: int = 0
    duration: float = 0.0
    rate_hz: float = 0.0
    report: dict = field(default_factory=dict)
    ok: bool = False
    row_mask: Any = None
    col_mask: Any = None

    def is_usable(self) -> bool:
        return self.ok


def build_baseline(frames: Sequence[GestureFrame], rows: int, cols: int,
                   config: Optional[GestureConfig] = None, *,
                   row_mask=None, col_mask=None,
                   tolerate_unusable_lines: bool = False) -> tuple[BaselineModel, dict]:
    """ZH: 从静止基线段估计每点基线中位数、稳健噪声与质量标记。高阻超量程基线用明确的
    100 MΩ 量程边界给出保守电导下界并加标记；无效/饱和/保留/零码不算 0 Ω。
    row_mask / col_mask 用于大板接小阵列：只统计已确认连接的行/列，未接通道不参与基线
    诊断、噪声门限与坏线判定；当连接集合未知时 tolerate_unusable_lines=True 把整条不可用
    的线列为“未接或坏线”待确认，而不是直接阻断基线。
    EN: Estimate per-point median baseline, robust noise and quality marks from the
    stationary segment. High-R over-range baselines use the explicit 100 MOhm range
    boundary as a conservative conductance lower bound and are marked; invalid /
    saturated / reserved / zero codes are never treated as 0 ohm.  row_mask / col_mask
    support a small sensor on a larger board: only confirmed connected rows/cols are
    counted, so unused channels never enter baseline diagnostics, noise gates or bad-line
    decisions.  When the connected set is unknown, tolerate_unusable_lines=True reports
    entirely unusable lines as unconnected-or-bad candidates needing user confirmation
    instead of blocking the baseline outright."""
    cfg = config or DEFAULT_CONFIG
    good = [f for f in frames if isinstance(f, GestureFrame) and f.rows == rows and f.cols == cols
            and f.codes.size == rows * cols]
    n = len(good)
    rmask = np.ones(rows, dtype=bool) if row_mask is None else np.asarray(row_mask, dtype=bool).reshape(rows)
    cmask = np.ones(cols, dtype=bool) if col_mask is None else np.asarray(col_mask, dtype=bool).reshape(cols)
    cell_mask = rmask[:, None] & cmask[None, :]
    notes: dict = {
        "frames": n, "requested_frames": len(frames), "rows": rows, "cols": cols,
        "reasons": [], "warnings": [], "guidance": [],
        "bad_cells": 0, "bad_rows": [], "bad_cols": [], "bad_lines": [],
        "over_range_cells": 0, "over_range_rows": [], "over_range_cols": [],
        "over_range_ratio": 0.0, "over_range_cells_sample": [],
        "jitter": False, "jitter_lines": [], "noise_ratio_median": 0.0,
        "unstable_cells": 0, "unstable_lines": [],
        "suspect_pressure_cells": 0, "suspect_pressure_lines": [],
        "suspect_pressure_cells_sample": [],
        "excluded_rows": [int(i) + 1 for i in range(rows) if not rmask[i]],
        "excluded_cols": [int(j) + 1 for j in range(cols) if not cmask[j]],
        "unusable_lines": [],
        "baseline_mode": "full" if (bool(rmask.all()) and bool(cmask.all())) else "masked",
    }
    if tolerate_unusable_lines:
        notes["baseline_mode"] = "tolerate_unusable"
    empty_model = BaselineModel(
        rows=rows, cols=cols, g0=np.full((rows, cols), np.nan), g_upper=np.full((rows, cols), 1.0 / r16.MAX_OHMS),
        mode=np.full((rows, cols), MODE_BAD, dtype=np.uint8), noise=np.full((rows, cols), np.inf),
        cell_gate=np.full((rows, cols), np.inf), row_line_noise=np.full(rows, np.inf),
        col_line_noise=np.full(cols, np.inf), row_gate=np.full(rows, np.inf),
        col_gate=np.full(cols, np.inf), report=notes,
    )
    if n == 0:
        notes["ready"] = False
        notes["ok"] = False
        notes["reasons"] = ["not_ready"]
        notes["guidance"] = ["wait_baseline"]
        return empty_model, notes
    times, recv, source, clock = _frame_clock(good)
    duration = float(times[-1] - times[0])
    diffs = np.diff(times)
    frame_dt = float(np.median(diffs)) if diffs.size else 0.0
    if diffs.size:
        positive = diffs[diffs > 0]
        if positive.size:
            frame_dt = float(np.median(positive))
    rate = (n - 1) / duration if duration > 0 else 0.0
    notes.update({"duration_s": _jnum(duration, 4), "frame_dt": _jnum(frame_dt, 6),
                  "rate_hz": _jnum(rate, 4), "timebase": source,
                  "us_backwards": clock.get("us_backwards", 0),
                  "recv_backwards": clock.get("recv_backwards", 0)})
    codes = np.stack([f.codes.reshape(rows, cols) for f in good], axis=0)  # (N,R,C) uint16
    ohm = r16.R16_LUT[codes]
    qid = r16.QUALITY_ID[codes]
    valid = (qid == 0) & (codes >= 1) & (codes <= r16.MAX_CODE) & np.isfinite(ohm) & (ohm > 0.0)
    over = codes == r16.OVER_RANGE
    raw_valid = valid.copy()
    raw_over = over.copy()
    # ZH: 未接/排除单元不参与任何统计。 EN: Excluded (unused) cells take part in no statistics.
    valid &= cell_mask[None, :, :]
    over &= cell_mask[None, :, :]
    bad = cell_mask[None, :, :] & ~(valid | over)
    # ZH: 连接集合未知时，整条无有效/无超量程响应的线先归为“不可用（未接或坏线）”。
    # EN: With an unknown connected set, lines with no valid/over-range response are first
    # classified as unusable (unconnected-or-bad) candidates.
    unusable_row = np.zeros(rows, dtype=bool)
    unusable_col = np.zeros(cols, dtype=bool)
    unusable_lines: list = []
    if tolerate_unusable_lines:
        raw_ok = valid | over
        for i in range(rows):
            if rmask[i] and cmask.any() and not bool(raw_ok[:, i, cmask].any()):
                unusable_row[i] = True
        for j in range(cols):
            if cmask[j] and rmask.any() and not bool(raw_ok[:, rmask, j].any()):
                unusable_col[j] = True
        unusable_cells = (unusable_row[:, None] | unusable_col[None, :]) & cell_mask
        if np.any(unusable_cells):
            valid &= ~unusable_cells[None, :, :]
            over &= ~unusable_cells[None, :, :]
            bad &= ~unusable_cells[None, :, :]
            notes["baseline_mode"] = "tolerate_unusable"
        for i in range(rows):
            if unusable_row[i]:
                unusable_lines.append({"group": GROUP_ROW, "index": int(i) + 1})
        for j in range(cols):
            if unusable_col[j]:
                unusable_lines.append({"group": GROUP_COL, "index": int(j) + 1})
        notes["unusable_lines"] = unusable_lines
    else:
        unusable_row = ~rmask
        unusable_col = ~cmask
    active_cells = cell_mask & ~(unusable_row[:, None] | unusable_col[None, :])
    # ZH: 已确认的未接通道不参与任何基线诊断/报警/坏线统计；但仍需一个“监视基线”来
    # 识别未接线上的异常响应（疑似多余/串线），只用于提示复查，绝不自动重新绑定或计入已接通道。
    # EN: Confirmed unused channels take part in no baseline diagnostics/alarms/bad-line stats;
    # however a separate "monitor baseline" is still needed to detect unexpected responses on
    # unconnected lines (suspect extra/crosstalk).  It only asks for a recheck and never
    # auto-rebinds or counts as a connected channel.
    monitor_cells = ~active_cells
    nvalid = valid.sum(axis=0).astype(np.int64)
    nover = over.sum(axis=0).astype(np.int64)
    nbad = bad.sum(axis=0).astype(np.int64)
    needed_valid = max(3, int(math.ceil(cfg.baseline_min_valid_fraction * n)))
    needed_over = max(3, int(math.ceil(0.9 * n)))
    mode = np.full((rows, cols), MODE_BAD, dtype=np.uint8)
    ok_mask = nvalid >= needed_valid
    over_mask = (~ok_mask) & (nover > 0) & ((nvalid + nover) >= needed_over)
    mode[ok_mask] = MODE_OK
    mode[over_mask] = MODE_OVER
    g0 = np.full((rows, cols), np.nan, dtype=np.float64)
    noise = np.full((rows, cols), np.inf, dtype=np.float64)
    with np.errstate(all="ignore"):
        G = np.where(valid, 1.0 / np.where(valid, ohm, 1.0), np.nan)
        if np.any(ok_mask):
            med = np.nanmedian(G[:, ok_mask], axis=0)
            g0[ok_mask] = med
            absdev = np.abs(G[:, ok_mask] - med[None, :])
            mad = np.nanmedian(absdev, axis=0)
            nz = 1.4826 * mad
            nz = np.where(np.isfinite(nz), nz, 0.0)
            # ZH: 用相邻帧差分的中位绝对偏差估计噪声：缓慢漂移的逐帧差分很小，不会把噪声
            # 估大而漏判“基线不稳”；抖动则会在差分里显现。
            # EN: Estimate noise from the MAD of frame-to-frame differences: slow drift has
            # tiny frame-to-frame jumps and cannot inflate the noise estimate and hide an
            # unstable baseline, while jitter shows up in the differences.
            if n >= 4:
                dG = np.diff(G[:, ok_mask], axis=0)
                with np.errstate(all="ignore"):
                    dmed = np.nanmedian(dG, axis=0)
                    dmad = np.nanmedian(np.abs(dG - dmed[None, :]), axis=0)
                nz_d = 1.4826 * np.nan_to_num(dmad) / math.sqrt(2.0)
                nz = np.where(np.isfinite(nz_d), nz_d, nz)
            noise[ok_mask] = np.maximum.reduce([nz, 0.002 * med, np.full_like(med, 1.0e-8)])
        noise[over_mask] = cfg.over_range_noise
        g0[over_mask] = 0.0
        # Monitor baseline for excluded/unused cells (diagnostics never read these as active).
        # ZH: 未接通道的监视基线：仅用于识别异常响应，不进入任何已接通道诊断。
        # EN: Monitor baseline for excluded/unused cells: only detects unexpected responses,
        # never enters connected-channel diagnostics.
        if np.any(monitor_cells):
            raw_nvalid = raw_valid.sum(axis=0).astype(np.int64)
            raw_nover = raw_over.sum(axis=0).astype(np.int64)
            mon_ok = monitor_cells & (raw_nvalid >= needed_valid)
            mon_over = monitor_cells & (~mon_ok) & (raw_nover > 0) & ((raw_nvalid + raw_nover) >= needed_over)
            G_raw = np.where(raw_valid, 1.0 / np.where(raw_valid, ohm, 1.0), np.nan)
            if np.any(mon_ok):
                med_m = np.nanmedian(G_raw[:, mon_ok], axis=0)
                g0[mon_ok] = med_m
                nz_m = 1.4826 * np.nanmedian(np.abs(G_raw[:, mon_ok] - med_m[None, :]), axis=0)
                nz_m = np.where(np.isfinite(nz_m), nz_m, 0.0)
                if n >= 4:
                    dG_m = np.diff(G_raw[:, mon_ok], axis=0)
                    dmad_m = np.nanmedian(np.abs(dG_m - np.nanmedian(dG_m, axis=0)[None, :]), axis=0)
                    nz_dm = 1.4826 * np.nan_to_num(dmad_m) / math.sqrt(2.0)
                    nz_m = np.where(np.isfinite(nz_dm), nz_dm, nz_m)
                noise[mon_ok] = np.maximum.reduce([nz_m, 0.002 * med_m, np.full_like(med_m, 1.0e-8)])
                mode[mon_ok] = MODE_OK
            if np.any(mon_over):
                g0[mon_over] = 0.0
                noise[mon_over] = cfg.over_range_noise
                mode[mon_over] = MODE_OVER
    g_upper = np.full((rows, cols), 1.0 / r16.MAX_OHMS, dtype=np.float64)  # 1e-8 S
    cell_gate = np.where(np.isfinite(noise), np.maximum(cfg.line_gate_factor * noise, cfg.cell_gate_floor), np.inf)
    # ZH: 已接线只由已接单元决定门限；未接线使用监视基线决定门限（仅用于异常响应提示）。
    # EN: Connected lines derive their gate only from active cells; unused lines use the
    # monitor baseline gate (only for unexpected-response hints).
    noise_active = np.where(active_cells, noise, np.inf)
    noise_monitor = np.where(monitor_cells, noise, np.inf)
    active_row_flags = np.array([bool(rmask[i] and not unusable_row[i]) for i in range(rows)], dtype=bool)
    active_col_flags = np.array([bool(cmask[j] and not unusable_col[j]) for j in range(cols)], dtype=bool)
    row_noise = np.where(active_row_flags, _line_noise_from_cells(noise_active, 1, cfg.top_k),
                         _line_noise_from_cells(noise_monitor, 1, cfg.top_k))
    col_noise = np.where(active_col_flags, _line_noise_from_cells(noise_active, 0, cfg.top_k),
                         _line_noise_from_cells(noise_monitor, 0, cfg.top_k))
    row_noise = np.where(np.isfinite(row_noise), row_noise, np.inf)
    col_noise = np.where(np.isfinite(col_noise), col_noise, np.inf)
    row_gate = np.where(np.isfinite(row_noise), np.maximum(cfg.line_gate_factor * row_noise, cfg.line_gate_floor), np.inf)
    col_gate = np.where(np.isfinite(col_noise), np.maximum(cfg.line_gate_factor * col_noise, cfg.line_gate_floor), np.inf)
    median_g0 = float(np.median(g0[ok_mask])) if np.any(ok_mask) else 0.0
    cap_abs = max(cfg.outlier_cap_floor, cfg.outlier_cap_factor * median_g0)

    # --- diagnostics | ZH: 基线诊断
    bad_mask = (mode == MODE_BAD) & active_cells
    over_mask_cells = (mode == MODE_OVER) & active_cells
    notes["bad_cells"] = int(bad_mask.sum())
    notes["bad_rows"], notes["bad_cols"] = _lines_with(bad_mask, 0)
    notes["over_range_cells"] = int(over_mask_cells.sum())
    notes["over_range_rows"], notes["over_range_cols"] = _lines_with(over_mask_cells, 0)
    notes["over_range_ratio"] = _jnum(over_mask_cells.mean() if rows * cols else 0.0, 4)
    oi = np.argwhere(over_mask_cells)
    notes["over_range_cells_sample"] = [[int(r) + 1, int(c) + 1] for r, c in oi[:12]]

    bad_lines = []
    used_row_idx = [i for i in range(rows) if rmask[i] and not unusable_row[i]]
    used_col_idx = [j for j in range(cols) if cmask[j] and not unusable_col[j]]
    for i in used_row_idx:
        bn = int(bad_mask[i, used_col_idx].sum())
        avail = len(used_col_idx)
        if bn > 0 and (bn >= avail / 2.0 or int((mode[i, used_col_idx] != MODE_BAD).sum()) == 0):
            bad_lines.append({"group": GROUP_ROW, "index": i + 1, "bad_cells": bn})
    for j in used_col_idx:
        bn = int(bad_mask[used_row_idx, j].sum())
        avail = len(used_row_idx)
        if bn > 0 and (bn >= avail / 2.0 or int((mode[used_row_idx, j] != MODE_BAD).sum()) == 0):
            bad_lines.append({"group": GROUP_COL, "index": j + 1, "bad_cells": bn})
    notes["bad_lines"] = bad_lines

    # jitter | ZH: 抖动
    noise_ratio = np.full((rows, cols), np.nan)
    if np.any(ok_mask):
        noise_ratio[ok_mask] = noise[ok_mask] / np.maximum(g0[ok_mask], 1e-12)
    nr = noise_ratio[ok_mask]
    if nr.size:
        med_nr = float(np.median(nr))
        frac_hi = float((nr > cfg.baseline_jitter_cell_ratio).mean())
        notes["noise_ratio_median"] = _jnum(med_nr, 4)
        notes["noise_ratio_cell_fraction"] = _jnum(frac_hi, 4)
        jitter_mask = ok_mask & (noise_ratio > cfg.baseline_jitter_cell_ratio)
        if med_nr > cfg.baseline_jitter_median_ratio or frac_hi >= cfg.baseline_jitter_cell_fraction:
            notes["jitter"] = True
            notes["jitter_cells"] = int(jitter_mask.sum())
            notes["jitter_rows"], notes["jitter_cols"] = _lines_with(jitter_mask, 0)

    # unstable / drift | ZH: 基线不稳/漂移（分半中位数差）
    unstable_mask = np.zeros((rows, cols), dtype=bool)
    half = n // 2
    if half >= 2 and n - half >= 2 and np.any(ok_mask):
        with np.errstate(all="ignore"):
            g1 = np.nanmedian(G[:half][:, ok_mask], axis=0)
            g2 = np.nanmedian(G[half:][:, ok_mask], axis=0)
        drift_vals = np.abs(g2 - g1)
        ok_g = g0[ok_mask]
        ok_n = noise[ok_mask]
        thresh = np.maximum(cfg.baseline_drift_sigmas * ok_n, cfg.baseline_drift_ratio * ok_g)
        unstable_sub = np.isfinite(drift_vals) & (drift_vals > thresh)
        idx = np.argwhere(ok_mask)
        for k in np.where(unstable_sub)[0]:
            r, c = idx[k]
            unstable_mask[r, c] = True
    notes["unstable_cells"] = int(unstable_mask.sum())
    notes["unstable_rows"], notes["unstable_cols"] = _lines_with(unstable_mask, 0)

    # suspect constant pressure | ZH: 常压/短路可疑点（相对阵列中位数显著偏高的电导）
    suspect_mask = np.zeros((rows, cols), dtype=bool)
    if np.any(ok_mask) and ok_mask.sum() >= 8:
        logs = np.log10(np.maximum(g0[ok_mask], 1e-15))
        med_log = float(np.median(logs))
        mad_log = float(np.median(np.abs(logs - med_log)))
        robust_sigma = 1.4826 * mad_log
        threshold = med_log + max(cfg.baseline_pressure_sigmas * robust_sigma, cfg.baseline_pressure_floor)
        idx = np.argwhere(ok_mask)
        for k in np.where(logs > threshold)[0]:
            r, c = idx[k]
            if g0[r, c] > 2.5 * median_g0:
                suspect_mask[r, c] = True
    notes["suspect_pressure_cells"] = int(suspect_mask.sum())
    sp_rows, sp_cols = _lines_with(suspect_mask, 0)
    suspect_lines = []
    sc = int(suspect_mask.sum())
    if sc >= 3:
        row_counts = suspect_mask.sum(axis=1)
        col_counts = suspect_mask.sum(axis=0)
        for i in np.where(row_counts >= 2)[0]:
            suspect_lines.append({"group": GROUP_ROW, "index": int(i) + 1, "cells": int(row_counts[i])})
        for j in np.where(col_counts >= 2)[0]:
            suspect_lines.append({"group": GROUP_COL, "index": int(j) + 1, "cells": int(col_counts[j])})
    notes["suspect_pressure_lines"] = suspect_lines
    notes["suspect_pressure_cells_sample"] = [[int(r) + 1, int(c) + 1] for r, c in np.argwhere(suspect_mask)[:12]]

    # reasons / gating | ZH: 基线阻断原因与指引
    ready = n >= cfg.baseline_min_frames and duration >= cfg.baseline_min_seconds
    reasons = []
    guidance = []
    if n < cfg.baseline_min_frames:
        reasons.append({"code": "baseline_frames", "frames": n, "required": cfg.baseline_min_frames})
        guidance.append("keep_still")
    if duration < cfg.baseline_min_seconds:
        reasons.append({"code": "baseline_too_short", "duration_s": _jnum(duration, 3),
                        "required_s": cfg.baseline_min_seconds})
        guidance.append("keep_still")
    total_cells = max(1, int(active_cells.sum()))
    if int(active_cells.sum()) == 0:
        reasons.append({"code": "baseline_bad_lines", "lines": [], "bad_cells": 0,
                        "detail": "no usable cells after masks/unusable lines"})
        guidance.append("check_bad_lines")
    if bad_lines:
        reasons.append({"code": "baseline_bad_lines", "lines": bad_lines,
                        "bad_cells": int(bad_mask.sum())})
        guidance.append("check_bad_lines")
    if (int(bad_mask.sum()) / total_cells) > cfg.baseline_bad_cell_limit:
        reasons.append({"code": "baseline_bad_cells", "bad_cells": int(bad_mask.sum()),
                        "bad_rows": notes["bad_rows"], "bad_cols": notes["bad_cols"]})
        if "check_bad_lines" not in guidance:
            guidance.append("check_bad_lines")
    if unusable_lines:
        notes["warnings"].append({"code": "baseline_unusable_lines", "lines": unusable_lines,
                                  "policy": "unconnected_or_bad_needs_confirmation"})
        guidance.append("check_unused_or_bad_lines")
    if notes["jitter"]:
        reasons.append({"code": "baseline_jitter", "noise_ratio_median": notes.get("noise_ratio_median"),
                        "rows": notes.get("jitter_rows", []), "cols": notes.get("jitter_cols", [])})
        guidance.append("check_contact")
    if unstable_mask.sum() >= 3 or (unstable_mask.sum() / total_cells) > cfg.baseline_unstable_fraction:
        reasons.append({"code": "baseline_unstable", "cells": int(unstable_mask.sum()),
                        "rows": notes["unstable_rows"], "cols": notes["unstable_cols"]})
        guidance.append("keep_still")
    if suspect_lines:
        reasons.append({"code": "baseline_pressure_suspect", "cells": sc, "lines": suspect_lines,
                        "sample_cells": notes["suspect_pressure_cells_sample"]})
        guidance.append("relax_hand")
    if over_mask_cells.any():
        warn = {"code": "baseline_over_range", "cells": int(over_mask_cells.sum()),
                "ratio": notes["over_range_ratio"], "rows": notes["over_range_rows"],
                "cols": notes["over_range_cols"], "policy": "conservative_lower_bound",
                "bound_ohm": r16.MAX_OHMS}
        notes["warnings"].append(warn)
        if "over_range_conservative" not in guidance:
            guidance.append("over_range_conservative")
    notes["reasons"] = reasons
    notes["guidance"] = guidance
    notes["ready"] = bool(ready)
    notes["ok"] = bool(ready and not reasons)
    notes["baseline_seconds"] = cfg.baseline_min_seconds
    notes["baseline_min_frames"] = cfg.baseline_min_frames
    model = BaselineModel(
        rows=rows, cols=cols, g0=g0, g_upper=g_upper, mode=mode, noise=noise, cell_gate=cell_gate,
        row_line_noise=row_noise, col_line_noise=col_noise, row_gate=row_gate, col_gate=col_gate,
        frame_dt=frame_dt, median_g0=median_g0, cap_abs=cap_abs, frames=n, duration=duration,
        rate_hz=rate, report=notes, ok=bool(notes["ok"]), row_mask=rmask, col_mask=cmask,
    )
    return model, notes


def _aggregate_frame(baseline: BaselineModel, codes, rows: int, cols: int,
                     config: Optional[GestureConfig] = None) -> dict:
    """ZH: 单帧增量聚合：R16 解码 -> 电导增量 ΔG（高阻基线用保守下界）-> 噪声门限/封顶 ->
    每行/列取最强 top_k 有效点求和。 EN: Per-frame incremental aggregation: R16 decode ->
    conductance delta dG (conservative lower bound for high-R baselines) -> noise gate/cap ->
    sum of the strongest top_k valid points per row/column."""
    cfg = config or DEFAULT_CONFIG
    c2 = np.asarray(codes, dtype=np.uint16).reshape(rows, cols)
    ohm = r16.R16_LUT[c2]
    qid = r16.QUALITY_ID[c2]
    valid = (qid == 0) & (c2 >= 1) & (c2 <= r16.MAX_CODE) & np.isfinite(ohm) & (ohm > 0.0)
    over = c2 == r16.OVER_RANGE
    G = np.zeros((rows, cols), dtype=np.float64)
    if np.any(valid):
        G[valid] = 1.0 / ohm[valid]
    delta = np.full((rows, cols), np.nan, dtype=np.float64)
    over_baseline = baseline.mode == MODE_OVER
    ok_baseline = baseline.mode == MODE_OK
    m = ok_baseline & valid
    delta[m] = G[m] - baseline.g0[m]
    m2 = ok_baseline & over
    delta[m2] = 0.0  # cannot be more conductive than over-range; no press evidence | ZH: 超量程不提供按压证据
    m3 = over_baseline & valid
    delta[m3] = G[m3] - baseline.g_upper[m3]  # conservative lower bound | ZH: 保守下界
    m4 = over_baseline & over
    delta[m4] = 0.0
    masked = ~np.isfinite(delta)
    delta = np.where(masked, 0.0, np.maximum(delta, 0.0))
    delta = np.minimum(delta, baseline.cap_abs)
    gate = np.where(np.isfinite(baseline.cell_gate), baseline.cell_gate, 1.0e9)
    dp = np.maximum(delta - gate, 0.0)
    dp = np.where(masked, 0.0, dp)
    row_s = _topk_sum(dp, axis=1, k=cfg.top_k)
    col_s = _topk_sum(dp, axis=0, k=cfg.top_k)
    return {"row_s": row_s, "col_s": col_s,
            "masked_fraction": float(masked.mean()) if masked.size else 0.0,
            "valid_fraction": float((~masked).mean()) if masked.size else 0.0,
            "zero_evidence_fraction": float((dp <= 0).mean()) if dp.size else 0.0}


# ---------------------------------------------------------------------------
# Channel metrics / axis analysis | ZH: 通道指标与轴分析
# ---------------------------------------------------------------------------
def _runs(active: np.ndarray, gap_tol: int = 1) -> list[tuple[int, int]]:
    "ZH: 连续 True 区间（允许至多 gap_tol 帧的内部缺口被合并）。 EN: Contiguous True runs (internal gaps of at most gap_tol frames are merged)."
    runs: list[tuple[int, int]] = []
    start = None
    gap = 0
    last_true = None
    for i, flag in enumerate(active):
        if flag:
            if start is None:
                start = i
            else:
                gap = 0
            last_true = i
        else:
            if start is not None:
                gap += 1
                if gap > gap_tol:
                    runs.append((start, last_true))
                    start = None
                    gap = 0
    if start is not None:
        runs.append((start, last_true))
    return runs


def _channel_metrics(s: np.ndarray, times: np.ndarray, dt: float, line_noise: float,
                     cfg: GestureConfig) -> dict:
    """ZH: 单条线的时间序列指标：峰值/SNR、主要接触区间、相对 45% 峰值的加权时间中心、
    宽度、活性帧、多峰（回退/双指）与边界峰。 EN: Per-line series metrics: peak/SNR,
    primary contact interval, weighted time center relative to 45% of peak, width, active
    frames, multiple lobes (backtrack / two fingers) and boundary peak."""
    s = np.asarray(s, dtype=np.float64)
    n = int(s.size)
    line_noise = max(float(line_noise), 1e-15)
    out = {
        "detected": False, "peak": 0.0, "peak_idx": 0, "snr": 0.0,
        "threshold": 0.0, "centroid": 0.0, "centroid_frames": 0.0,
        "onset": 0.0, "offset": 0.0, "active_frames": 0, "total_active_frames": 0,
        "width_frames": 0, "eff_width_frames": 0.0, "peak_interior": False,
        "bimodal": False, "lobes": [], "reasons": [],
    }
    if n == 0:
        return out
    peak = float(s.max())
    peak_idx = int(np.argmax(s))
    snr = peak / line_noise
    threshold = max(cfg.peak_fraction * peak, cfg.line_gate_factor * line_noise)
    active = s > threshold
    runs = _runs(active, gap_tol=1)
    if runs:
        primary = None
        for a, b in runs:
            if a <= peak_idx <= b:
                primary = (a, b)
                break
        if primary is None:
            primary = max(runs, key=lambda ab: (s[ab[0]:ab[1] + 1].sum(), ab[1] - ab[0]))
    else:
        primary = (peak_idx, peak_idx)
    a, b = primary
    w = np.maximum(s[a:b + 1] - threshold, 0.0)
    wsum = float(w.sum())
    if wsum > 0:
        centroid = float((w * times[a:b + 1]).sum() / wsum)
    else:
        centroid = float(times[peak_idx])
    eff_width = wsum / max(peak, 1e-12)
    width_frames = int(b - a + 1)
    total_active = int(active.sum())
    lobes = []
    for ra, rb in runs:
        seg = s[ra:rb + 1]
        lp = float(seg.max())
        if lp >= 0.4 * peak and lp > cfg.line_gate_factor * line_noise:
            li = int(np.argmax(seg)) + ra
            lobes.append({"onset": float(times[ra]), "offset": float(times[rb]),
                          "peak": lp, "peak_time": float(times[li]),
                          "peak_idx": int(li), "active_frames": int(rb - ra + 1)})
    detected = bool(snr >= cfg.detect_snr and peak > 0 and total_active > 0 and
                    peak > cfg.line_gate_factor * line_noise)
    out.update({
        "detected": detected, "peak": peak, "peak_idx": peak_idx, "snr": snr,
        "threshold": threshold, "centroid": centroid,
        "centroid_frames": centroid / dt if dt > 0 else 0.0,
        "onset": float(times[a]), "offset": float(times[b]),
        "active_frames": int(active[a:b + 1].sum()), "total_active_frames": total_active,
        "primary": (int(a), int(b)),
        "width_frames": width_frames, "eff_width_frames": float(eff_width),
        "peak_interior": bool(a < peak_idx < b),
        "bimodal": bool(len(lobes) >= 2), "lobes": lobes,
    })
    return out


def _series_correlation(x: np.ndarray, y: np.ndarray) -> float:
    "ZH: 两条线时间序列的皮尔逊相关（常量序列返回 0）。 EN: Pearson correlation of two line series (constant series -> 0)."
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.size != y.size or x.size < 2:
        return 0.0
    xm = x - x.mean()
    ym = y - y.mean()
    denom = float(np.sqrt((xm * xm).sum() * (ym * ym).sum()))
    if denom <= 1e-18:
        return 0.0
    return float((xm * ym).sum() / denom)


@dataclass
class AxisResult:
    axis: str
    kind: str = KIND_TRAINING
    run_id: int = 0
    reverse: bool = False
    along_group: Optional[str] = None
    expected_group: Optional[str] = None
    axis_label: str = "undetermined"   # normal | swapped_candidate | ambiguous | undetermined
    order: tuple = ()                  # spatial order of detected along board channels (1-based)
    pass_order: tuple = ()             # chronological order of detected along board channels (1-based)
    mapping: tuple = ()                # board channel -> sensor index (1-based) along its axis; None = missing
    mapping_complete: bool = False
    alternatives: tuple = ()           # alternative spatial orders from ties/synchronized pairs
    channels: tuple = ()               # per-channel dicts for all channels of the along group
    coverage: tuple = (0, 0)
    status: str = STATUS_REJECTED
    auto_ok: bool = False
    blockers: tuple = ()
    warnings: tuple = ()
    issues: tuple = ()
    guidance: tuple = ()
    spacing_ok: bool = True
    min_spacing_frames: float = 0.0
    duration: float = 0.0
    target_seconds: Optional[int] = None
    too_fast: bool = False
    effective_rate: float = 0.0
    contact_frames: int = 0
    local_gap_max: int = 0
    dropped_frames: int = 0
    duplicates: int = 0
    group_evidence: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    run_start_frame_no: int = 0
    run_end_frame_no: int = 0
    # small-array / unused-channel evidence | ZH: 小阵列与未接通道信息
    detected_ids: tuple = ()
    expected_connected: tuple = ()
    unused: tuple = ()
    extra: tuple = ()
    missing: tuple = ()
    missing_count: int = 0
    target_lines: Optional[int] = None
    sensor_count: Optional[int] = None
    known_connected: bool = False
    unused_required: bool = False
    unused_ambiguity: bool = False
    size_provisional: bool = False

    def to_dict(self) -> dict:
        d = {
            "axis": self.axis, "kind": self.kind, "run_id": self.run_id, "reverse": self.reverse,
            "along_group": self.along_group, "expected_group": self.expected_group,
            "axis_label": self.axis_label, "order": list(self.order), "pass_order": list(self.pass_order),
            "mapping": list(self.mapping), "mapping_complete": self.mapping_complete,
            "alternatives": [list(o) for o in self.alternatives],
            "channels": [_jsonable(c) for c in self.channels],
            "coverage": {"detected": int(self.coverage[0]), "total": int(self.coverage[1])},
            "status": self.status, "auto_ok": self.auto_ok, "blockers": list(self.blockers),
            "warnings": list(self.warnings), "issues": [_jsonable(i) for i in self.issues],
            "guidance": list(self.guidance), "spacing_ok": self.spacing_ok,
            "min_spacing_frames": _jnum(self.min_spacing_frames, 4),
            "duration_s": _jnum(self.duration, 4), "target_seconds": self.target_seconds,
            "too_fast": self.too_fast, "effective_rate_hz": _jnum(self.effective_rate, 4),
            "contact_frames": self.contact_frames, "local_gap_max": self.local_gap_max,
            "dropped_frames": self.dropped_frames, "duplicates": self.duplicates,
            "group_evidence": _jsonable(self.group_evidence), "evidence": _jsonable(self.evidence),
            "run_start_frame_no": self.run_start_frame_no, "run_end_frame_no": self.run_end_frame_no,
            "detected_ids": list(self.detected_ids), "expected_connected": list(self.expected_connected),
            "unused": list(self.unused), "extra": list(self.extra), "missing": list(self.missing),
            "missing_count": int(self.missing_count), "target_lines": self.target_lines,
            "sensor_count": self.sensor_count, "known_connected": bool(self.known_connected),
            "unused_required": bool(self.unused_required),
            "unused_ambiguity": bool(self.unused_ambiguity),
            "size_provisional": bool(self.size_provisional),
        }
        return d


def _jsonable(obj):
    "ZH: 递归转换为 JSON 安全结构。 EN: Recursively convert to JSON-safe structures."
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (np.ndarray,)):
        return [_jsonable(v) for v in obj.tolist()]
    if isinstance(obj, (np.floating, float)):
        return _jnum(obj)
    if isinstance(obj, (np.integer, int)) and not isinstance(obj, bool):
        return int(obj)
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return obj


def analyze_axis(run: "AxisRun", axis: str, baseline: BaselineModel,
                 config: Optional[GestureConfig] = None) -> AxisResult:
    """ZH: 分析一次划动：先判断轴（覆盖/时间展开/宽度），再对沿运动方向通道按时间中心
    排序；重复性、间距、同步、回退、两指、端点、连续性、缺帧与峰值形状逐项检查。
    不对未排序通道做空间平滑，不按线号打破并列。 EN: Analyze one swipe: determine the
    axis first (coverage / temporal spread / width), then order along-motion channels by
    time center; check spacing, synchronization, backtrack, two contacts, endpoints,
    continuity, dropped frames and peak shape.  No spatial smoothing before ordering and
    no tie-breaking by channel number."""
    cfg = config or DEFAULT_CONFIG
    rows, cols = run.rows, run.cols
    expected = GROUP_COL if axis == AXIS_HORIZONTAL else GROUP_ROW
    n = int(run.times.size)
    dt = run.dt if run.dt > 0 else (baseline.frame_dt if baseline.frame_dt > 0 else 0.0)
    # ZH: 连接策略给出的“实际跨过线数”（小阵列 9x9 为 9，而非板端 12）；缺省回退板端尺寸。
    # EN: "Actually crossed lines" from the connection policy (9 for a 9x9 on a 12x12 board,
    # not the board's 12); falls back to board dimensions when no policy target exists.
    policy0 = getattr(run, "policy", None)
    target_lines_policy = policy0.target_for_run(axis) if policy0 is not None else None
    target_lines_expected = target_lines_policy if target_lines_policy is not None else (cols if axis == AXIS_HORIZONTAL else rows)
    rate = run.effective_rate
    target = recommended_swipe_seconds(target_lines_expected, rate, cfg) if rate > 0 else None
    contact_frames = n
    duration = run.duration
    if n == 0:
        return AxisResult(axis=axis, expected_group=expected, status=STATUS_REJECTED,
                          blockers=("axis_undetermined",), axis_label="undetermined",
                          run_id=run.run_id, reverse=run.reverse, guidance=("retry_swipe",))
    row_s = run.row_s
    col_s = run.col_s
    series = {GROUP_ROW: row_s, GROUP_COL: col_s}
    sizes = {GROUP_ROW: rows, GROUP_COL: cols}
    line_noises = {GROUP_ROW: baseline.row_line_noise, GROUP_COL: baseline.col_line_noise}
    line_gates = {GROUP_ROW: baseline.row_gate, GROUP_COL: baseline.col_gate}

    metrics: dict = {}
    for g in (GROUP_ROW, GROUP_COL):
        entries = []
        arr = series[g]
        for j in range(sizes[g]):
            m = _channel_metrics(arr[:, j], run.times, dt, float(line_noises[g][j]), cfg)
            m["board"] = j + 1
            entries.append(m)
        metrics[g] = entries

    # --- group-level axis evidence | ZH: 组级轴向证据
    policy = getattr(run, "policy", None)
    if target_lines_policy is None and policy is not None:
        target_lines_policy = policy.target_for_run(axis)
    group_ev = {}
    qualify = {}
    group_pool: dict = {}
    for g in (GROUP_ROW, GROUP_COL):
        entries = metrics[g]
        count = len(entries)
        detected_ids_all = [e["board"] for e in entries if e["detected"]]
        known = policy.known_for(g) if policy is not None else None
        if known is not None:
            known_set_g = {int(b) for b in known}
            pool_ids = [b for b in detected_ids_all if b in known_set_g]
            extras_ids = [b for b in detected_ids_all if b not in known_set_g]
            total = len(known_set_g)
            cov = len(pool_ids) / max(1, total)
            cov_kind = "known_set"
        else:
            pool_ids = list(detected_ids_all)
            extras_ids = []
            if target_lines_policy is not None:
                total = int(target_lines_policy)
                cov_kind = "target_lines"
            else:
                # ZH: 目标尺寸未知时用“两组中较多响应线数”作相对覆盖，未接通道不压低覆盖率。
                # EN: With an unknown target size, coverage is relative to the larger detected
                # group so unused channels do not depress the along-motion coverage.
                n_row = len([e for e in metrics[GROUP_ROW] if e["detected"]])
                n_col = len([e for e in metrics[GROUP_COL] if e["detected"]])
                total = max(1, max(n_row, n_col))
                cov_kind = "relative_detected"
            cov = len(pool_ids) / max(1, total)
        group_pool[g] = {"known": None if known is None else tuple(int(b) for b in known),
                         "pool": pool_ids, "extras": extras_ids, "total": int(total), "cov_kind": cov_kind}
        pool_entries = [e for e in entries if e["board"] in set(pool_ids)]
        if len(pool_entries) >= 2:
            cents = [e["centroid"] for e in pool_entries]
            spread = (max(cents) - min(cents)) / duration if duration > 0 else 0.0
            widths = [e["width_frames"] for e in pool_entries]
            width_ratio = (float(np.median(widths)) / contact_frames) if contact_frames else 0.0
            eff_w = [e["eff_width_frames"] for e in pool_entries]
            eff_ratio = (float(np.median(eff_w)) / contact_frames) if contact_frames else 0.0
        else:
            spread = 0.0
            width_ratio = 0.0
            eff_ratio = 0.0
        # ZH: 沿运动方向的组应覆盖大部分应响应线、时间中心明显展开、单线持续时间短于整划。
        # EN: The along-motion group should cover most expected lines, spread clearly in time
        # and have per-line duration shorter than the whole swipe.
        q = bool(len(pool_entries) >= 1 and cov >= cfg.axis_min_coverage and spread >= cfg.axis_min_spread
                 and eff_ratio <= cfg.max_eff_width_ratio and width_ratio <= cfg.max_width_ratio)
        qualify[g] = q
        group_ev[g] = {"lines": count, "detected": len(pool_entries), "detected_all": len(detected_ids_all),
                       "coverage": _jnum(cov, 4), "coverage_kind": cov_kind, "target": int(total),
                       "unknown_connected": known is None, "known_set": known is not None,
                       "extras": extras_ids, "spread": _jnum(spread, 4),
                       "median_width_ratio": _jnum(width_ratio, 4),
                       "median_eff_width_ratio": _jnum(eff_ratio, 4), "qualifies": q}

    axis_state = "undetermined"
    along: Optional[str] = None
    if qualify[GROUP_ROW] and qualify[GROUP_COL]:
        axis_state = "ambiguous"
        axis_label = "ambiguous"
    elif qualify[GROUP_ROW]:
        along = GROUP_ROW
        axis_state = "normal" if expected == GROUP_ROW else "swapped_candidate"
        axis_label = axis_state
    elif qualify[GROUP_COL]:
        along = GROUP_COL
        axis_state = "normal" if expected == GROUP_COL else "swapped_candidate"
        axis_label = axis_state
    else:
        # ZH: 都不满足：两者都有一定展开则判为对角/宽接触歧义，否则无法判定运动轴。
        # EN: Neither qualifies: if both spread somewhat, call it diagonal/wide ambiguity;
        # otherwise the motion axis is undetermined.
        if group_ev[GROUP_ROW]["spread"] >= 0.20 and group_ev[GROUP_COL]["spread"] >= 0.20:
            axis_label = "ambiguous"
            axis_state = "ambiguous"
        else:
            axis_label = "undetermined"
            axis_state = "undetermined"
    # ZH: 目标尺寸未知时，用实际响应到的沿运动通道数估算“实际跨过线数”和建议用时。
    # EN: With an unknown target size, estimate the actually crossed lines and pace target
    # from the detected along-motion channel count.
    if target_lines_policy is None and along is not None:
        pool_n = len(group_pool[along]["pool"])
        if pool_n >= 2:
            target_lines_expected = pool_n
            target = recommended_swipe_seconds(target_lines_expected, rate, cfg) if rate > 0 else None

    blockers: list[str] = []
    warnings: list[str] = []
    issues: list[dict] = []
    guidance: list[str] = []

    def add_issue(code: str, *, group: Optional[str] = None, board: Optional[int] = None,
                  detail: Optional[dict] = None, blocker: bool = True, warn: bool = False):
        item = {"code": code, "group": group, "board": board, "detail": detail or {}}
        issues.append(item)
        if blocker and code not in blockers:
            blockers.append(code)
        if warn and code not in warnings:
            warnings.append(code)

    # --- global contact checks | ZH: 整次接触检查
    too_fast = False
    if target is not None and duration < cfg.too_fast_factor * target:
        too_fast = True
    along_expected_len = target_lines_expected
    if along is not None:
        along_expected_len = int(group_pool[along]["total"]) if group_pool[along]["cov_kind"] in ("known_set", "target_lines") else max(1, len(group_pool[along]["pool"]))
        if along_expected_len < 2 and len(group_pool[along]["pool"]) >= 2:
            along_expected_len = len(group_pool[along]["pool"])
    if contact_frames < max(cfg.min_contact_frames, cfg.min_frames_per_line * along_expected_len):
        too_fast = True
    if along is not None and contact_frames < cfg.min_frames_per_line * along_expected_len:
        too_fast = True
    if too_fast:
        add_issue("too_fast", detail={"duration_s": _jnum(duration, 3), "target_seconds": target,
                                      "contact_frames": contact_frames})
        guidance.append("slow_down")
        if target is not None:
            guidance.append("target_seconds")

    # dropped frames / local gaps inside contact | ZH: 接触区间内的丢帧与局部缺口
    gaps = run.gaps_before
    missing_before = np.maximum(np.asarray(gaps, dtype=np.int64) - 1, 0)
    local_gap_max = int(missing_before.max()) if missing_before.size else 0
    dropped_frames = int(missing_before.sum())
    local_gap_positions = [int(i) for i in np.where(missing_before >= 2)[0]]
    if run.overflow:
        add_issue("queue_overflow", detail={"dropped": run.overflow_dropped})
        guidance.append("check_link")
    if run.finish_reason and run.finish_reason not in ("released", "ended"):
        add_issue("run_too_long" if run.finish_reason in ("too_long", "too_many_frames") else "bad_frame",
                  detail={"reason": run.finish_reason}, blocker=False, warn=True)
    if run.bad_frames > 0:
        add_issue("bad_frame", detail={"frames": run.bad_frames}, blocker=False, warn=True)
    if run.duplicates > 0:
        add_issue("duplicates", detail={"count": run.duplicates}, blocker=False, warn=True)
    if local_gap_positions:
        add_issue("local_gap", detail={"max_missing_frames": local_gap_max,
                                       "frames_with_gap": len(local_gap_positions),
                                       "missing_frames": dropped_frames})
        guidance.append("check_link")
        guidance.append("retry_swipe")
    elif dropped_frames > 0:
        add_issue("dropped_frames", detail={"missing_frames": dropped_frames}, blocker=False, warn=True)
        warnings.append("dropped_frames")

    # --- axis blockers | ZH: 轴向阻断
    if along is None:
        if axis_label == "ambiguous":
            add_issue("axis_ambiguous", detail={"group_evidence": group_ev})
            guidance.extend(["swipe_along_midline", "narrow_contact"])
        else:
            add_issue("axis_undetermined", detail={"group_evidence": group_ev})
            guidance.extend(["swipe_along_midline", "retry_swipe"])

    # --- multi-contact / backtrack detection | ZH: 两指与回退检测
    multi_contact = False
    backtrack = False
    if along is not None:
        along_metrics = metrics[along]
        # (a) per-line multiple lobes | ZH: 单线多峰
        bimodal = [e for e in along_metrics if e["detected"] and e["bimodal"]]
        if bimodal:
            pairs = []
            for e in bimodal:
                lobes = sorted(e["lobes"], key=lambda lb: lb["peak_time"])
                if len(lobes) >= 2:
                    pairs.append((lobes[0]["peak_time"], lobes[1]["peak_time"]))
            if len(pairs) >= 2:
                first = [p[0] for p in pairs]
                second = [p[1] for p in pairs]
                order_first = np.argsort(first)
                second_sorted = [second[k] for k in order_first]
                # ZH: 第二峰顺序相对第一峰整体倒序 -> 回退；同向 -> 两个独立触点。
                # EN: second lobes mostly reverse the first-lobe order -> backtrack; same order -> two contacts.
                dec = sum(1 for i in range(len(second_sorted) - 1) if second_sorted[i + 1] < second_sorted[i])
                inc = sum(1 for i in range(len(second_sorted) - 1) if second_sorted[i + 1] > second_sorted[i])
                backtrack = dec > inc
            elif len(pairs) == 1:
                # ZH: 单线双峰无法区分回退与双指；保守按多触点阻断。
                # EN: one bimodal line cannot distinguish backtrack from two contacts; block as multi-contact.
                backtrack = pairs[0][1] < pairs[0][0]
            multi_contact = not backtrack
            detail = {"channels": [e["board"] for e in bimodal], "lobes": len(pairs)}
            if backtrack:
                add_issue("backtrack", detail=detail)
                guidance.append("no_backtrack")
            else:
                add_issue("multiple_contacts", detail=detail)
                guidance.append("one_finger")
        # (b) spatial multi-hot heuristic on both groups | ZH: 空间多热点启发式
        if not (multi_contact or backtrack):
            hot_counts = {GROUP_ROW: [], GROUP_COL: []}
            for g in (GROUP_ROW, GROUP_COL):
                arr = series[g]
                gates = line_gates[g]
                finite_gate = np.where(np.isfinite(gates), gates, np.inf)
                for t in range(contact_frames):
                    row = arr[t]
                    mx = float(row.max()) if row.size else 0.0
                    if mx <= 0:
                        continue
                    thr = max(cfg.hot_count_fraction * mx, float(np.min(finite_gate)) if finite_gate.size else 0.0)
                    hot = int((row > thr).sum())
                    hot_counts[g].append(hot)
            med_hot = {g: (float(np.median(v)) if v else 0.0) for g, v in hot_counts.items()}
            limit = cfg.hot_count_threshold
            over_frames = 0
            for g in (GROUP_ROW, GROUP_COL):
                if med_hot[g] > limit:
                    over_frames = max(over_frames, sum(1 for v in hot_counts[g] if v > limit))
            if over_frames >= max(2, int(cfg.multi_contact_frame_fraction * contact_frames)):
                multi_contact = True
                add_issue("multiple_contacts", detail={"median_hot": {k: _jnum(v, 2) for k, v in med_hot.items()},
                                                       "threshold": limit})
                guidance.append("one_finger")
    if multi_contact:
        approach = "multiple_contacts"
    report_along = along

    # --- per-channel analysis of the along group | ZH: 沿运动方向组逐线分析
    channels: list[dict] = []
    order_spatial: tuple = ()
    alternatives: list[tuple] = []
    mapping: list = []
    mapping_complete = False
    coverage = (0, 0)
    spacing_ok = True
    min_spacing = 0.0
    min_spacing_chrono = 0.0
    detected_ids: tuple = ()
    expected_connected: tuple = ()
    unused_ids: tuple = ()
    extra_ids: tuple = ()
    missing_ids: tuple = ()
    missing_count = 0
    unused_required = False
    unused_ambiguity = False
    size_provisional = False
    sensor_count: Optional[int] = None
    known_connected = False
    if along is not None:
        entries = metrics[along]
        nline = len(entries)
        gp = group_pool[along]
        known_along = gp["known"]
        known_connected = known_along is not None
        known_set = set(known_along) if known_along is not None else None
        detected_all_entries = [e for e in entries if e["detected"]]
        detected_all_ids = [e["board"] for e in detected_all_entries]
        detected_map = {e["board"]: e for e in detected_all_entries}
        all_map = {e["board"]: e for e in entries}
        target_along = target_lines_policy
        # ZH: 建立“应连接通道集合”“多余”“缺失”“未接候选”。已知集合直接按预设；未知集合按
        # 目标尺寸或响应通道数推断，但绝不静默取最强 N 根——数量不符时阻断并报告。
        # EN: Build expected-connected, extra, missing and unused-candidate sets.  A known set
        # follows the preset; an unknown set is inferred from the target size or detected count,
        # but the strongest N are never silently picked - count mismatches block and are reported.
        if known_set is not None:
            expected_ids = [b for b in known_along if b in detected_map]
            extra_list = [b for b in detected_all_ids if b not in known_set]
            missing_list = [b for b in known_along if b not in detected_map]
            missing_n = len(missing_list)
            sensor_count = len(known_along)
            structural_complete = (missing_n == 0 and len(expected_ids) == len(known_along))
            unused_list = [b for b in range(1, nline + 1) if b not in known_set]
            unused_required = False
            size_provisional = False
        elif target_along is not None:
            target_n = int(target_along)
            sensor_count = target_n
            if len(detected_all_ids) > target_n:
                expected_ids = list(detected_all_ids)
                extra_list = list(detected_all_ids)
                missing_list = []
                missing_n = 0
                structural_complete = False
            elif len(detected_all_ids) < target_n:
                expected_ids = list(detected_all_ids)
                extra_list = []
                missing_list = []
                missing_n = int(target_n - len(detected_all_ids))
                structural_complete = False
            else:
                expected_ids = list(detected_all_ids)
                extra_list = []
                missing_list = []
                missing_n = 0
                structural_complete = True
            unused_list = [b for b in range(1, nline + 1) if b not in set(detected_all_ids)]
            unused_required = True
            size_provisional = False
        else:
            expected_ids = list(detected_all_ids)
            extra_list = []
            missing_list = []
            missing_n = max(0, 2 - len(detected_all_ids))
            structural_complete = (len(detected_all_ids) >= 2)
            sensor_count = len(detected_all_ids) if len(detected_all_ids) >= 2 else None
            unused_list = [b for b in range(1, nline + 1) if b not in set(detected_all_ids)]
            unused_required = True
            size_provisional = True
        expected_set = set(expected_ids)
        expected_count_eff = int(sensor_count if sensor_count is not None else max(1, len(expected_ids)))
        coverage = (len(expected_ids), expected_count_eff)
        detected = [detected_map[b] for b in expected_ids]
        missing_entries = [all_map[b] for b in missing_list] if known_set is not None else []
        extra_entries = [detected_map[b] for b in extra_list if b in detected_map]
        unused_entries = [e for e in entries if e["board"] in set(unused_list)]
        detected_ids = tuple(detected_all_ids)
        expected_connected = tuple(expected_ids)
        unused_ids = tuple(unused_list)
        extra_ids = tuple(extra_list)
        missing_ids = tuple(missing_list)
        missing_count = int(missing_n)
        unused_ambiguity = bool(unused_required and len(unused_list) > 0)
        if missing_n > 0 or missing_list:
            add_issue("missing_channels", detail={"group": along, "boards": list(missing_list),
                                                  "missing_count": int(missing_n),
                                                  "expected": int(expected_count_eff),
                                                  "detected": len(detected_all_ids),
                                                  "coverage": {"detected": len(expected_ids), "total": expected_count_eff}})
            guidance.extend(["swipe_edge_to_edge", "retry_swipe", "check_unused_or_bad_lines"])
        if extra_list:
            add_issue("extra_channels", detail={"group": along, "boards": list(extra_list),
                                                "count": len(extra_list), "expected": int(expected_count_eff),
                                                "detected": len(detected_all_ids)})
            guidance.extend(["check_unused_lines", "manual_review", "retry_swipe"])
        if unused_required:
            guidance.extend(["confirm_unused_channels", "check_unused_lines"])
        # chronological sort; explicit tie detection; display tie-break only for stable output.
        # ZH: 先按时间中心排序并显式记录并列；线号只用于稳定显示，不代表置信或打破并列。
        # EN: sort by time center and record ties explicitly; channel number only stabilises
        # display and never expresses confidence or breaks a tie.
        chrono = sorted(detected, key=lambda e: (e["centroid"], e["board"]))
        tie_pairs: list[tuple[int, int]] = []
        synchronized_pairs: list[tuple[int, int]] = []
        for i in range(len(chrono) - 1):
            a = chrono[i]
            b = chrono[i + 1]
            diff_frames = (b["centroid"] - a["centroid"]) / dt if dt > 0 else 0.0
            synced = False
            corr = 0.0
            if abs(diff_frames) < cfg.synchronized_frames:
                sa = series[along][:, a["board"] - 1]
                sb = series[along][:, b["board"] - 1]
                corr = _series_correlation(sa, sb)
                if corr >= cfg.synchronized_correlation:
                    synced = True
                    synchronized_pairs.append((a["board"], b["board"]))
            if abs(diff_frames) < cfg.tie_frames or synced:
                tie_pairs.append((a["board"], b["board"]))
            if synced:
                reasons = ["synchronized", "crosstalk"]
                if corr >= cfg.rigid_short_correlation:
                    reasons.append("rigid_short")
                for e in (a, b):
                    for r in reasons:
                        if r not in e["reasons"]:
                            e["reasons"].append(r)
                add_issue("synchronized", detail={"boards": [a["board"], b["board"]], "correlation": _jnum(corr, 5),
                                                  "centroid_delta_frames": _jnum(diff_frames, 3)})
                guidance.extend(["check_shorted_lines", "manual_review"])
                if corr >= cfg.rigid_short_correlation:
                    add_issue("rigid_short", detail={"boards": [a["board"], b["board"]], "correlation": _jnum(corr, 5)})
        # spacing in chronological order | ZH: 时间顺序相邻间距
        spacing_fail_boards: set[int] = set()
        diffs = []
        for i in range(len(chrono) - 1):
            a = chrono[i]
            b = chrono[i + 1]
            df = (b["centroid"] - a["centroid"]) / dt if dt > 0 else 0.0
            diffs.append(df)
            a["spacing_next_frames"] = _jnum(df, 4)
            b["spacing_prev_frames"] = _jnum(df, 4)
            if df < cfg.min_spacing_frames:
                spacing_fail_boards.add(a["board"])
                spacing_fail_boards.add(b["board"])
                for e in (a, b):
                    if "spacing" not in e["reasons"]:
                        e["reasons"].append("spacing")
        if diffs:
            min_spacing_chrono = min(diffs)
            min_spacing = min_spacing_chrono
            spacing_ok = not spacing_fail_boards
        if spacing_fail_boards:
            add_issue("spacing", detail={"boards": sorted(spacing_fail_boards),
                                         "min_spacing_frames": _jnum(min_spacing_chrono, 4),
                                         "required_frames": cfg.min_spacing_frames})
            guidance.extend(["slow_down", "target_seconds"])
        elif len(detected) < 2 and not missing_list and missing_n == 0 and expected_count_eff >= 2:
            spacing_ok = False
            add_issue("spacing", detail={"boards": [], "min_spacing_frames": 0.0,
                                         "required_frames": cfg.min_spacing_frames})
        # per-channel reason pass | ZH: 逐线原因
        first_chrono = chrono[0] if chrono else None
        last_chrono = chrono[-1] if chrono else None
        contact_start_t = float(run.times[0])
        contact_end_t = float(run.times[-1])
        tol_t = cfg.endpoint_tolerance_frames * dt
        for e in entries:
            if not e["detected"]:
                continue
            if e["board"] not in expected_set:
                e["reasons"] = ["unexpected_response"]
                e["status"] = "extra"
                continue
            # samples / width / peak / endpoints / continuity | ZH: 样本、宽度、峰形、端点、连续性
            if e["active_frames"] < cfg.min_active_frames:
                e["reasons"].append("samples")
            if contact_frames and ((e["eff_width_frames"] / contact_frames) > cfg.max_eff_width_ratio
                                   or (e["width_frames"] / contact_frames) > cfg.max_width_ratio):
                e["reasons"].append("width")
            if not e["peak_interior"]:
                e["reasons"].append("peak")
            if first_chrono is not None and e["board"] == first_chrono["board"]:
                if e["onset"] > contact_start_t + tol_t or e["peak_idx"] <= e["primary"][0]:
                    e["reasons"].append("endpoint")
            if last_chrono is not None and e["board"] == last_chrono["board"]:
                if e["offset"] < contact_end_t - tol_t or e["peak_idx"] >= e["primary"][1]:
                    e["reasons"].append("endpoint")
            # continuity: local gap inside primary interval | ZH: 主区间内的局部缺口
            a_i, b_i = e["primary"]
            gt = np.where(missing_before[a_i:b_i + 1] >= 2)[0]
            if gt.size:
                e["reasons"].append("continuity")
            if local_gap_positions and ("continuity" not in e["reasons"]):
                gpos = [i for i in local_gap_positions if a_i < i <= b_i]
                if gpos:
                    e["reasons"].append("continuity")
            if extra_list and known_set is None:
                e["reasons"].append("extra_channels")
            seen_r = set()
            e["reasons"] = [r for r in e["reasons"] if not (r in seen_r or seen_r.add(r))]
            e["status"] = STATUS_REVIEW if e["reasons"] else STATUS_CONFIRMED
        for board in sorted(spacing_fail_boards):
            for e in chrono:
                if e["board"] == board and "spacing" not in e["reasons"]:
                    e["reasons"].append("spacing")
                    e["status"] = STATUS_REVIEW
        for e in missing_entries:
            e["status"] = STATUS_MISSING
            if e["peak"] <= 0:
                e["reasons"].append("not_detected")
            elif e["snr"] < cfg.detect_snr:
                e["reasons"].append("weak")
            else:
                e["reasons"].append("noise")
            if e["active_frames"] < cfg.min_active_frames:
                e["reasons"].append("samples")
        # endpoint / continuity aggregate blockers | ZH: 端点/连续性汇总
        endpoint_bad = [e["board"] for e in detected if "endpoint" in e["reasons"]]
        if endpoint_bad:
            add_issue("endpoint", detail={"boards": endpoint_bad})
            guidance.append("swipe_edge_to_edge")
        continuity_bad = [e["board"] for e in detected if "continuity" in e["reasons"]]
        if continuity_bad:
            add_issue("continuity", detail={"boards": continuity_bad})
            guidance.append("retry_swipe")
        width_bad = [e["board"] for e in detected if "width" in e["reasons"]]
        if width_bad:
            add_issue("width", detail={"boards": width_bad})
            guidance.extend(["narrow_contact", "swipe_along_midline"])
        peak_bad = [e["board"] for e in detected if "peak" in e["reasons"]]
        if peak_bad:
            add_issue("peak", detail={"boards": peak_bad})
            guidance.append("swipe_steadily")
        samples_bad = [e["board"] for e in detected if "samples" in e["reasons"]]
        if samples_bad:
            add_issue("samples", detail={"boards": samples_bad}, blocker=False, warn=True)
            if "slow_down" not in guidance:
                guidance.append("slow_down")

        # spatial order (reverse applied after chronological sort) | ZH: 空间顺序（反向划动在此倒序）
        chrono_order = [e["board"] for e in chrono]
        spatial = list(reversed(chrono_order)) if run.reverse else list(chrono_order)
        order_spatial = tuple(spatial)
        pass_order = tuple(chrono_order)
        if tie_pairs:
            add_issue("ambiguous_order", detail={"pairs": [list(p) for p in tie_pairs]})
            guidance.append("retry_reverse")
            spatial_pairs = []
            for a_b, b_b in tie_pairs:
                pa = spatial.index(a_b) if a_b in spatial else -1
                pb = spatial.index(b_b) if b_b in spatial else -1
                if pa >= 0 and pb >= 0:
                    spatial_pairs.append((min(pa, pb), max(pa, pb)))
            for pa, pb in spatial_pairs[:8]:
                alt = list(spatial)
                alt[pa], alt[pb] = alt[pb], alt[pa]
                alternatives.append(tuple(alt))
        # mapping: board channel -> sensor position (1-based), inverse of spatial order.
        # ZH: 正向通过顺序求逆：通过顺序 C3,C1,C2 -> 板端 C1/C2/C3 = 传感器 C2/C3/C1。
        # EN: invert the passing order: pass order C3,C1,C2 -> board C1/C2/C3 = sensor C2/C3/C1.
        mapping_full = [None] * nline
        assign_mapping = bool((structural_complete and not extra_list and missing_n == 0)
                              or (known_set is not None and structural_complete))
        if assign_mapping:
            for pos, board in enumerate(spatial):
                mapping_full[board - 1] = pos + 1
        mapping = mapping_full
        mapping_complete = bool(structural_complete and not extra_list and missing_n == 0 and sensor_count is not None)
        if not mapping_complete and "manual_review" not in guidance:
            guidance.append("manual_review")
        # channels output: spatial connected first, then missing, extra, unused/unresolved | ZH: 输出通道
        channels_sorted: list[dict] = []
        seen_b: set[int] = set()
        for pos, board in enumerate(spatial):
            e = detected_map[board]
            c = _channel_dict(e, along, axis=axis, target=mapping_full[board - 1], cfg=cfg)
            c["position"] = pos + 1
            c["connected"] = True
            channels_sorted.append(c)
            seen_b.add(board)
        for e in missing_entries:
            if e["board"] in seen_b:
                continue
            c = _channel_dict(e, along, axis=axis, target=None, cfg=cfg, status=STATUS_MISSING)
            c["position"] = None
            c["connected"] = True
            channels_sorted.append(c)
            seen_b.add(e["board"])
        for e in extra_entries:
            if e["board"] in seen_b:
                continue
            if known_set is None and e["board"] in expected_set:
                continue
            c = _channel_dict(e, along, axis=axis, target=None, cfg=cfg, status="extra",
                              reasons=["unexpected_response"])
            c["position"] = None
            c["connected"] = False
            channels_sorted.append(c)
            seen_b.add(e["board"])
        for e in unused_entries:
            if e["board"] in seen_b:
                continue
            unresolved = bool(e["detected"] or (not known_connected and not structural_complete))
            st = "unresolved" if unresolved else "unused"
            rs = ["unused_or_unresponsive"] if unresolved else ["unused"]
            c = _channel_dict(e, along, axis=axis, target=None, cfg=cfg, status=st, reasons=rs,
                              detected_override=bool(e["detected"]))
            c["position"] = None
            c["connected"] = False
            channels_sorted.append(c)
            seen_b.add(e["board"])
        channels = channels_sorted

    # --- status / auto_ok | ZH: 状态与自动应用许可
    channel_review = [c for c in channels if c.get("status") not in (STATUS_CONFIRMED, "unused")]
    hard_present = any(b in HARD_BLOCKERS for b in blockers)
    axis_level_reject = any(b in ("axis_ambiguous", "axis_undetermined", "multiple_contacts", "backtrack",
                                 "queue_overflow", "run_too_long", "bad_frame") for b in blockers)
    has_missing = bool(any(c.get("status") in (STATUS_MISSING, "unresolved") for c in channels)
                       or missing_count > 0 or missing_ids)
    if along is None or axis_level_reject:
        status = STATUS_REJECTED
    elif has_missing:
        status = STATUS_MISSING
    elif blockers or channel_review or not mapping_complete:
        status = STATUS_REVIEW
    else:
        status = STATUS_CONFIRMED
    auto_ok = bool(along is not None and status == STATUS_CONFIRMED and mapping_complete and spacing_ok
                   and not hard_present and not channel_review and not blockers)
    # dedupe guidance | ZH: 指引去重
    guidance = list(dict.fromkeys(guidance))
    if auto_ok:
        # ZH: 证据充分时仍保留“确认未接通道”指引（由候选层门控），其余重试提示清空。
        # EN: With sufficient evidence keep the confirm-unused guidance (gated at candidate
        # level) and clear retry hints.
        guidance = [g for g in guidance if g in ("confirm_unused_channels", "check_unused_lines")]
    if along is not None and not mapping_complete and "manual_review" not in guidance:
        guidance.append("manual_review")
    blockers_t = tuple(dict.fromkeys(blockers))
    warnings_t = tuple(dict.fromkeys(warnings))
    # Evidence summary | ZH: 证据摘要
    evidence = {
        "timebase": run.timebase, "duration_s": _jnum(duration, 4), "contact_frames": contact_frames,
        "frame_dt": _jnum(dt, 6), "effective_rate_hz": _jnum(rate, 4),
        "target_seconds": target, "too_fast": too_fast,
        "spacing_ok": spacing_ok, "min_spacing_frames": _jnum(min_spacing_chrono, 4),
        "coverage": {"detected": int(coverage[0]), "total": int(coverage[1])},
        "dropped_frames": dropped_frames, "local_gap_max": local_gap_max,
        "duplicates": run.duplicates, "finish_reason": run.finish_reason,
        "reverse": run.reverse, "rows": rows, "cols": cols,
        "detected_ids": list(detected_ids), "expected_connected": list(expected_connected),
        "unused_ids": list(unused_ids), "extra_ids": list(extra_ids), "missing_ids": list(missing_ids),
        "missing_count": int(missing_count), "known_connected": bool(known_connected),
        "target_lines": target_lines_policy, "sensor_count": sensor_count,
        "unused_required": bool(unused_required), "unused_ambiguity": bool(unused_ambiguity),
        "size_provisional": bool(size_provisional),
        "coverage_kind": group_pool.get(along, {}).get("cov_kind") if along is not None else None,
    }
    return AxisResult(
        axis=axis, kind=run.kind, run_id=run.run_id, reverse=run.reverse,
        along_group=along, expected_group=expected, axis_label=axis_label,
        order=order_spatial, pass_order=tuple(channels_chrono(metrics[along])) if along is not None else (),
        mapping=tuple(mapping), mapping_complete=mapping_complete,
        alternatives=tuple(alternatives), channels=tuple(channels), coverage=coverage,
        status=status, auto_ok=auto_ok, blockers=blockers_t, warnings=warnings_t,
        issues=tuple(issues), guidance=tuple(guidance), spacing_ok=spacing_ok,
        min_spacing_frames=min_spacing_chrono, duration=duration, target_seconds=target,
        too_fast=too_fast, effective_rate=rate, contact_frames=contact_frames,
        local_gap_max=local_gap_max, dropped_frames=dropped_frames, duplicates=run.duplicates,
        group_evidence=group_ev, evidence=evidence,
        run_start_frame_no=run.run_start_frame_no, run_end_frame_no=run.run_end_frame_no,
        detected_ids=detected_ids, expected_connected=expected_connected, unused=unused_ids,
        extra=extra_ids, missing=missing_ids, missing_count=missing_count,
        target_lines=target_lines_policy, sensor_count=sensor_count, known_connected=known_connected,
        unused_required=unused_required, unused_ambiguity=unused_ambiguity,
        size_provisional=size_provisional,
    )


def along_lines_ok_ge2(nline: int) -> bool:
    "ZH: 沿运动方向线数至少为 2 才需要相邻间距。 EN: At least two lines are needed for adjacent spacing."
    return int(nline) >= 2


def channels_chrono(entries) -> list:
    "ZH: 按时间中心列出检测到的通道号。 EN: Chronological list of detected channel numbers."
    det = [e for e in entries if e["detected"]]
    return [e["board"] for e in sorted(det, key=lambda e: (e["centroid"], e["board"]))]


def _channel_dict(e: dict, group: str, *, axis: str, target: Optional[int], cfg: GestureConfig,
                  status: Optional[str] = None, reasons=None, detected_override: Optional[bool] = None) -> dict:
    "ZH: 将内部通道指标转为候选中的通道记录。 EN: Convert internal channel metrics into a candidate channel record."
    rs = list(e.get("reasons", []) if reasons is None else reasons)
    det = bool(e.get("detected")) if detected_override is None else bool(detected_override)
    st = status or e.get("status") or (STATUS_MISSING if not e["detected"] else (STATUS_REVIEW if rs else STATUS_CONFIRMED))
    prefix = "R" if group == GROUP_ROW else "C"
    return {
        "board": int(e["board"]), "board_label": f"{prefix}{int(e['board'])}", "group": group,
        "axis": axis, "target": target, "status": st, "reasons": rs,
        "snr": _jnum(e.get("snr"), 3), "peak": _jnum(e.get("peak"), 9),
        "centroid_s": _jnum(e.get("centroid"), 5),
        "centroid_frames": _jnum(e.get("centroid_frames"), 3),
        "onset_s": _jnum(e.get("onset"), 5), "offset_s": _jnum(e.get("offset"), 5),
        "active_frames": int(e.get("active_frames", 0)),
        "width_frames": int(e.get("width_frames", 0)),
        "eff_width_frames": _jnum(e.get("eff_width_frames"), 3),
        "spacing_prev_frames": _jnum(e.get("spacing_prev_frames"), 3),
        "spacing_next_frames": _jnum(e.get("spacing_next_frames"), 3),
        "detected": det,
    }


# ---------------------------------------------------------------------------
# Merge / compare two runs for one axis | ZH: 同一轴两次划动的合并与比较
# ---------------------------------------------------------------------------
@dataclass
class MergeResult:
    """ZH: 合并结果：两次独立划动一致才可升级置信；冲突时保留两份候选，不按线号或
    稳定性挑一个。 EN: Merge result: only agreement of two independent runs can raise
    confidence; on conflict both candidates are kept and neither channel number nor
    stability is used to pick a winner."""

    axis: str
    status: str = "incomplete"       # agree | conflict | incomplete
    order: tuple = ()
    mapping: tuple = ()
    candidates: tuple = ()           # tuple of spatial orders (all kept on conflict)
    mapping_complete: bool = False
    confident: bool = False
    reasons: tuple = ()
    guidance: tuple = ()
    run_ids: tuple = ()
    evidence: dict = field(default_factory=dict)

    @property
    def conflict(self) -> bool:
        return self.status == "conflict"

    def to_dict(self) -> dict:
        return {
            "axis": self.axis, "status": self.status, "order": list(self.order),
            "mapping": list(self.mapping), "candidates": [list(c) for c in self.candidates],
            "mapping_complete": self.mapping_complete, "confident": self.confident,
            "conflict": self.conflict, "reasons": list(self.reasons),
            "guidance": list(self.guidance), "run_ids": list(self.run_ids),
            "evidence": _jsonable(self.evidence),
        }


def _axis_hard(result: AxisResult) -> bool:
    "ZH: 该轴是否含硬阻断或硬通道原因（间距/同步/连续性）；软告警可经反向重划确认。 EN: Whether an axis has hard blockers or hard channel reasons (spacing/synchronized/continuity); soft warnings may be confirmed by a reverse retry."
    if any(b in HARD_BLOCKERS for b in result.blockers):
        return True
    hard_ch = {"spacing", "synchronized", "rigid_short", "continuity"}
    for c in result.channels:
        if any(r in hard_ch for r in c.get("reasons", [])):
            return True
    return False


def merge_axis_runs(a: AxisResult, b: AxisResult) -> MergeResult:
    """ZH: 合并同一轴的两次划动（如正向+反向重划）。映射完全一致且无硬阻断才置信；
    冲突或残缺时保留全部候选顺序，绝不用线号、排序稳定性或与恒等映射的接近程度裁决。
    EN: Merge two runs of the same axis (e.g. forward + reverse retry).  Confident only
    when mappings agree completely and neither has hard blockers; on conflict or
    incompleteness every candidate order is kept, never decided by channel number,
    sort stability or closeness to identity."""
    if a.axis != b.axis:
        raise ValueError("merge_axis_runs requires runs of the same axis")
    axis = a.axis
    run_ids = (a.run_id, b.run_id)
    ev = {"a": {"run_id": a.run_id, "reverse": a.reverse, "status": a.status,
                "order": list(a.order), "mapping": list(a.mapping),
                "blockers": list(a.blockers), "coverage": list(a.coverage)},
          "b": {"run_id": b.run_id, "reverse": b.reverse, "status": b.status,
                "order": list(b.order), "mapping": list(b.mapping),
                "blockers": list(b.blockers), "coverage": list(b.coverage)}}
    if a.along_group is not None and b.along_group is not None and a.along_group != b.along_group:
        orders = []
        for r in (a, b):
            if r.order and r.order not in orders:
                orders.append(tuple(r.order))
        return MergeResult(axis=axis, status="conflict", candidates=tuple(orders), run_ids=run_ids,
                           reasons=("axis_conflict",), guidance=("retry_axis", "manual_review"),
                           evidence={**ev, "reason": "observed different groups"})
    if not (a.mapping_complete and b.mapping_complete) or not a.order or not b.order:
        orders = []
        for r in (a, b):
            if r.order and tuple(r.order) not in orders:
                orders.append(tuple(r.order))
        reasons = ("mapping_incomplete",) if not (a.mapping_complete and b.mapping_complete) else ("candidate_incomplete",)
        return MergeResult(axis=axis, status="incomplete", candidates=tuple(orders), run_ids=run_ids,
                           reasons=reasons, guidance=("retry_swipe", "manual_review"), evidence=ev)
    map_a = tuple(a.mapping)
    map_b = tuple(b.mapping)
    if map_a == map_b:
        hard = _axis_hard(a) or _axis_hard(b)
        residual = tuple(dict.fromkeys(list(a.blockers) + list(b.blockers)))
        confident = not hard
        reasons = () if confident else tuple(dict.fromkeys(list(residual) + (["merge_review"] if residual else [])))
        guidance = () if confident else tuple(dict.fromkeys(list(a.guidance) + list(b.guidance) + ["retry_swipe"]))
        return MergeResult(axis=axis, status="agree", order=tuple(a.order), mapping=map_a,
                           candidates=(tuple(a.order), tuple(b.order)) if tuple(a.order) != tuple(b.order) else (tuple(a.order),),
                           mapping_complete=True, confident=confident, reasons=reasons,
                           guidance=guidance, run_ids=run_ids, evidence={**ev, "agree": True, "hard": hard})
    # conflict: keep both complete candidate orders, no tie-breaking. | ZH: 冲突保留两份候选，不做裁决。
    orders = []
    for r in (a, b):
        if tuple(r.order) not in orders:
            orders.append(tuple(r.order))
    return MergeResult(axis=axis, status="conflict", candidates=tuple(orders), run_ids=run_ids,
                       reasons=("merge_conflict",), guidance=("retry_axis", "manual_review"),
                       evidence={**ev, "agree": False})


# ---------------------------------------------------------------------------
# Candidate mapping | ZH: 候选映射
# ---------------------------------------------------------------------------
def _invert_perm(values: Sequence, n: int) -> list:
    "ZH: 反向索引：values[board-1] = sensor；返回 sensor -> board（缺失为 None）。 EN: Inverse index: values[board-1] = sensor; returns sensor -> board (None when missing)."
    inv: list = [None] * n
    for i, v in enumerate(values):
        if v is not None and 1 <= int(v) <= n:
            inv[int(v) - 1] = i + 1
    return inv


def _is_complete_perm(values: Sequence, n: int) -> bool:
    "ZH: 是否为 1..n 的完整排列（无 None/重复/越界）。 EN: Whether values form a complete permutation of 1..n (no None/duplicate/out-of-range)."
    if len(values) != n:
        return False
    try:
        ints = [int(v) for v in values]
    except Exception:
        return False
    if any(v is None for v in values):
        return False
    return sorted(ints) == list(range(1, n + 1))


def _mapping_for_order(order: Sequence, n: int) -> tuple:
    "ZH: 由空间顺序求逆得映射（一基）；缺失通道为 None。 EN: Invert a spatial order into a 1-based mapping; missing channels become None."
    out: list = [None] * n
    for pos, board in enumerate(order):
        try:
            b = int(board)
        except Exception:
            continue
        if 1 <= b <= n:
            out[b - 1] = pos + 1
    return tuple(out)


def _identity_mapping(rows: int, cols: int) -> dict:
    return {"row_to_sensor": tuple(range(1, rows + 1)), "col_to_sensor": tuple(range(1, cols + 1)),
            "axis_swap": False}


def _normalize_previous(previous_mapping: Optional[dict], board_rows: int, board_cols: int) -> dict:
    "ZH: 归一化用户当前映射（用于计算变化根数与轴向）；缺失按恒等旧逻辑。 EN: Normalize the user's current mapping (for changed-line counts and axis); absent -> legacy identity."
    if not isinstance(previous_mapping, dict):
        return _identity_mapping(board_rows, board_cols)
    try:
        r = tuple(previous_mapping.get("row_to_sensor") or [])
        c = tuple(previous_mapping.get("col_to_sensor") or [])
        swap = bool(previous_mapping.get("axis_swap", False))
        if len(r) != board_rows or len(c) != board_cols:
            return _identity_mapping(board_rows, board_cols)
        return {"row_to_sensor": tuple(None if v is None else int(v) for v in r),
                "col_to_sensor": tuple(None if v is None else int(v) for v in c), "axis_swap": swap}
    except Exception:
        return _identity_mapping(board_rows, board_cols)


def compute_changed(candidate: "WiringCandidate", previous_mapping: Optional[dict]) -> dict:
    "ZH: 相对当前/恒等映射的变化根数与轴向变化；小阵列另报未接通道（不计入重排根数）。 EN: Number of changed channels and axis change versus current/identity mapping; for small arrays unused channels are reported separately and not counted as reordered lines."
    prev = _normalize_previous(previous_mapping, candidate.board_rows, candidate.board_cols)
    row_changed = sum(1 for a, b in zip(candidate.row_to_sensor, prev["row_to_sensor"]) if a is not None and a != b)
    col_changed = sum(1 for a, b in zip(candidate.col_to_sensor, prev["col_to_sensor"]) if a is not None and a != b)
    axis_changed = bool(candidate.axis_swap) != bool(prev["axis_swap"])
    prev_unused_r = {i + 1 for i, v in enumerate(prev["row_to_sensor"]) if v is None}
    prev_unused_c = {j + 1 for j, v in enumerate(prev["col_to_sensor"]) if v is None}
    new_unused_r = set(int(v) for v in candidate.unused_rows)
    new_unused_c = set(int(v) for v in candidate.unused_cols)
    return {"rows": int(row_changed), "cols": int(col_changed), "axis": axis_changed,
            "total": int(row_changed + col_changed), "has_previous": isinstance(previous_mapping, dict),
            "previous_axis_swap": bool(prev["axis_swap"]),
            "previous_identity": prev == _identity_mapping(candidate.board_rows, candidate.board_cols),
            "unused_rows": sorted(int(v) for v in new_unused_r),
            "unused_cols": sorted(int(v) for v in new_unused_c),
            "unused_row_count": len(new_unused_r), "unused_col_count": len(new_unused_c),
            "newly_unused_rows": sorted(int(v) for v in (new_unused_r - prev_unused_r)),
            "newly_unused_cols": sorted(int(v) for v in (new_unused_c - prev_unused_c)),
            "previously_unused_rows": sorted(int(v) for v in (prev_unused_r - new_unused_r)),
            "previously_unused_cols": sorted(int(v) for v in (prev_unused_c - new_unused_c))}


@dataclass
class WiringCandidate:
    """ZH: 接线候选（自包含）。语义：板端 (row, col) 与传感器/用户坐标 (sensor_row, sensor_col)
    的关系为——
      axis_swap=False: S[row_to_sensor[row]-1, col_to_sensor[col]-1] = D[row, col]
      axis_swap=True : S[col_to_sensor[col]-1, row_to_sensor[row]-1] = D[row, col]
    其中 row_to_sensor 长度为 board_rows、col_to_sensor 长度为 board_cols，全部一基。
    轴互换时传感器尺寸为 (board_cols, board_rows)，row_to_sensor 的值是传感器列号，
    col_to_sensor 的值是传感器行号。仅在完整性成立时输出完整排列；缺证据处为 None。
    只表达相对排列，绝不包含 FPC 绝对脚号。

    EN: Self-contained wiring candidate.  Semantics for board (row, col) and sensor/user
    coordinates (sensor_row, sensor_col):
      axis_swap=False: S[row_to_sensor[row]-1, col_to_sensor[col]-1] = D[row, col]
      axis_swap=True : S[col_to_sensor[col]-1, row_to_sensor[row]-1] = D[row, col]
    row_to_sensor has length board_rows and col_to_sensor has length board_cols, all
    1-based.  With axis swap the sensor dimensions are (board_cols, board_rows);
    row_to_sensor values are sensor column numbers and col_to_sensor values are sensor
    row numbers.  Complete permutations are emitted only when completeness holds;
    missing evidence is None.  Only relative order is expressed; absolute FPC pin
    numbers are never included.
    """

    board_rows: int
    board_cols: int
    sensor_rows: int
    sensor_cols: int
    axis_swap: bool = False
    axis_state: str = "undetermined"
    axis_swap_confirmed: bool = False
    row_to_sensor: tuple = ()
    col_to_sensor: tuple = ()
    order_horizontal: tuple = ()
    order_vertical: tuple = ()
    order_horizontal_group: Optional[str] = None
    order_vertical_group: Optional[str] = None
    mapping_complete: bool = False
    order_confident: bool = True
    has_conflict: bool = False
    training_ok: bool = False
    check_passed: bool = False
    auto_applicable: bool = False
    status: str = STATUS_REVIEW
    confidence: str = "insufficient"
    manual: bool = False
    coverage: dict = field(default_factory=dict)
    channels: tuple = ()
    manual_review: tuple = ()
    alternatives: tuple = ()
    reasons: tuple = ()
    guidance: tuple = ()
    changed: dict = field(default_factory=dict)
    baseline: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    check: Any = None
    training_run_ids: tuple = ()
    training_end_frame_no: int = -1
    training_start_frame_no: int = 0
    schema: str = "arrayreader.wiring_gesture.candidate.v1"
    created_utc: str = ""
    base_reasons: tuple = ()
    base_guidance: tuple = ()
    # Small-array support (13) | ZH: 大板接小阵列——板端已接/未接通道、确认与临时尺寸标记
    connected_rows: tuple = ()
    connected_cols: tuple = ()
    unused_rows: tuple = ()
    unused_cols: tuple = ()
    unused_required: bool = False
    unused_confirmed: bool = False
    size_provisional: bool = False

    def __post_init__(self):
        # ZH: 从映射数组派生已接/未接通道（直接构造候选或手工修正时）；显式集合优先。
        # EN: Derive connected/unused board channels from the mapping arrays when not given
        # explicitly (direct construction / manual fix); explicit sets keep precedence.
        r2s = tuple(None if v is None else int(v) for v in self.row_to_sensor) if self.row_to_sensor else ()
        c2s = tuple(None if v is None else int(v) for v in self.col_to_sensor) if self.col_to_sensor else ()
        if r2s:
            object.__setattr__(self, "row_to_sensor", r2s)
        if c2s:
            object.__setattr__(self, "col_to_sensor", c2s)
        if r2s and not self.connected_rows:
            object.__setattr__(self, "connected_rows", tuple(i + 1 for i, v in enumerate(r2s) if v is not None))
        if c2s and not self.connected_cols:
            object.__setattr__(self, "connected_cols", tuple(j + 1 for j, v in enumerate(c2s) if v is not None))
        if r2s and not self.unused_rows and self.connected_rows:
            object.__setattr__(self, "unused_rows", tuple(i + 1 for i, v in enumerate(r2s) if v is None))
        if c2s and not self.unused_cols and self.connected_cols:
            object.__setattr__(self, "unused_cols", tuple(j + 1 for j, v in enumerate(c2s) if v is None))
        for _name in ("connected_rows", "connected_cols", "unused_rows", "unused_cols"):
            object.__setattr__(self, _name, tuple(int(v) for v in getattr(self, _name) if v is not None))

    # ---- derived helpers | ZH: 派生辅助
    def fingerprint(self) -> str:
        "ZH: 候选内容指纹（用于把独立核对绑定到具体候选；任何排序/轴变化都会改变它）。 EN: Candidate content fingerprint (ties an independent check to this exact candidate; any order/axis change alters it)."
        payload = json.dumps({
            "schema": self.schema, "board": [self.board_rows, self.board_cols],
            "sensor": [self.sensor_rows, self.sensor_cols], "axis_swap": self.axis_swap,
            "row_to_sensor": list(self.row_to_sensor), "col_to_sensor": list(self.col_to_sensor),
            "connected_rows": list(self.connected_rows), "connected_cols": list(self.connected_cols),
            "unused_rows": list(self.unused_rows), "unused_cols": list(self.unused_cols),
        }, sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    @property
    def row_to_sensor0(self) -> tuple:
        return tuple(None if v is None else int(v) - 1 for v in self.row_to_sensor)

    @property
    def col_to_sensor0(self) -> tuple:
        return tuple(None if v is None else int(v) - 1 for v in self.col_to_sensor)

    @property
    def sensor_row_to_board(self) -> tuple:
        "ZH: 传感器行 -> 板端索引（一基）。正常轴为板端行；轴互换时为板端列。 EN: Sensor row -> board index (1-based): board row normally, board column when axes are swapped."
        if not self.mapping_complete:
            return tuple([None] * self.sensor_rows)
        if not self.axis_swap:
            return tuple(_invert_perm(self.row_to_sensor, self.sensor_rows))
        return tuple(_invert_perm(self.col_to_sensor, self.sensor_rows))

    @property
    def sensor_col_to_board(self) -> tuple:
        "ZH: 传感器列 -> 板端索引（一基）。正常轴为板端列；轴互换时为板端行。 EN: Sensor column -> board index (1-based): board column normally, board row when axes are swapped."
        if not self.mapping_complete:
            return tuple([None] * self.sensor_cols)
        if not self.axis_swap:
            return tuple(_invert_perm(self.col_to_sensor, self.sensor_cols))
        return tuple(_invert_perm(self.row_to_sensor, self.sensor_cols))

    def board_for_sensor(self, sensor_row: int, sensor_col: int) -> Optional[tuple]:
        "ZH: 反查：传感器(行,列)一基 -> 板端(行,列)一基；未映射返回 None。 EN: Inverse lookup: 1-based sensor (row,col) -> 1-based board (row,col); None if unmapped."
        if not self.mapping_complete or not (1 <= sensor_row <= self.sensor_rows and 1 <= sensor_col <= self.sensor_cols):
            return None
        if not self.axis_swap:
            return (int(self.sensor_row_to_board[sensor_row - 1]), int(self.sensor_col_to_board[sensor_col - 1]))
        return (int(self.sensor_col_to_board[sensor_col - 1]), int(self.sensor_row_to_board[sensor_row - 1]))

    def sensor_for_board(self, board_row: int, board_col: int) -> Optional[tuple]:
        "ZH: 正查：板端(行,列)一基 -> 传感器(行,列)一基；未映射返回 None。 EN: Forward lookup: 1-based board (row,col) -> 1-based sensor (row,col); None if unmapped."
        if not (1 <= board_row <= self.board_rows and 1 <= board_col <= self.board_cols):
            return None
        if not self.axis_swap:
            r = self.row_to_sensor[board_row - 1]
            c = self.col_to_sensor[board_col - 1]
            if r is None or c is None:
                return None
            return (int(r), int(c))
        r = self.col_to_sensor[board_col - 1]
        c = self.row_to_sensor[board_row - 1]
        if r is None or c is None:
            return None
        return (int(r), int(c))

    def apply_to_matrix(self, data) -> np.ndarray:
        """ZH: 应用候选：D 为板端逻辑矩阵 (board_rows, board_cols)，返回传感器/用户坐标矩阵
        (sensor_rows, sensor_cols)。质量码等逐点数据用同一索引搬运。 EN: Apply the
        candidate: D is the board logical matrix (board_rows, board_cols); returns the
        sensor/user-coordinate matrix (sensor_rows, sensor_cols).  Per-point data such as
        quality codes move with the same indices."""
        arr = np.asarray(data)
        if arr.ndim != 2 or arr.shape != (self.board_rows, self.board_cols):
            raise ValueError(f"expected ({self.board_rows}, {self.board_cols}) matrix, got {arr.shape}")
        if not self.mapping_complete:
            raise ValueError("candidate mapping is incomplete")
        out = np.empty((self.sensor_rows, self.sensor_cols), dtype=arr.dtype)
        cr = [i for i, v in enumerate(self.row_to_sensor) if v is not None]
        cc = [j for j, v in enumerate(self.col_to_sensor) if v is not None]
        sub = arr[np.ix_(cr, cc)]                # connected board rows x connected board cols
        r0 = [int(self.row_to_sensor[i]) - 1 for i in cr]
        c0 = [int(self.col_to_sensor[j]) - 1 for j in cc]
        if not self.axis_swap:
            out[np.ix_(r0, c0)] = sub
        else:
            # ZH: 轴互换：row_to_sensor 值是传感器列号、col_to_sensor 值是传感器行号。
            # EN: Axis swap: row_to_sensor holds sensor columns; col_to_sensor holds sensor rows.
            out[np.ix_(c0, r0)] = sub.T
        return out

    def apply_to_quality(self, codes) -> np.ndarray:
        "ZH: 按候选搬运 R16 原码（质量标志随点移动）。 EN: Move raw R16 codes through the candidate (quality flags travel with points)."
        return self.apply_to_matrix(codes)

    def to_dict(self) -> dict:
        "ZH: 自包含映射字典（含一基/零基、逆映射、正反向排列、变化与核对摘要、不推断绝对脚号声明）。 EN: Self-contained mapping dict (1-based/0-based, inverse mappings, forward/reverse orders, change and check summary, no-absolute-pins statement)."
        check_summary = None
        if isinstance(self.check, CheckResult):
            check_summary = self.check.to_dict()
        elif isinstance(self.check, dict):
            check_summary = self.check
        r2s = self.row_to_sensor
        c2s = self.col_to_sensor
        return {
            "schema": self.schema, "created_utc": self.created_utc,
            "board_rows": int(self.board_rows), "board_cols": int(self.board_cols),
            "sensor_rows": int(self.sensor_rows), "sensor_cols": int(self.sensor_cols),
            "board_size": {"rows": int(self.board_rows), "cols": int(self.board_cols)},
            "sensor_size": {"rows": int(self.sensor_rows), "cols": int(self.sensor_cols)},
            "connected_rows": [int(v) for v in self.connected_rows],
            "connected_cols": [int(v) for v in self.connected_cols],
            "unused_rows": [int(v) for v in self.unused_rows],
            "unused_cols": [int(v) for v in self.unused_cols],
            "unused_required": bool(self.unused_required),
            "unused_confirmed": bool(self.unused_confirmed),
            "size_provisional": bool(self.size_provisional),
            "axis_swap": bool(self.axis_swap), "axis_state": self.axis_state,
            "axis_swap_confirmed": bool(self.axis_swap_confirmed),
            "row_to_sensor": [None if v is None else int(v) for v in r2s],
            "col_to_sensor": [None if v is None else int(v) for v in c2s],
            "row_to_sensor0": [None if v is None else int(v) - 1 for v in r2s],
            "col_to_sensor0": [None if v is None else int(v) - 1 for v in c2s],
            "sensor_row_to_board": [None if v is None else int(v) for v in self.sensor_row_to_board],
            "sensor_col_to_board": [None if v is None else int(v) for v in self.sensor_col_to_board],
            "order_horizontal": [int(v) for v in self.order_horizontal],
            "order_vertical": [int(v) for v in self.order_vertical],
            "order_horizontal_group": self.order_horizontal_group,
            "order_vertical_group": self.order_vertical_group,
            "mapping_complete": bool(self.mapping_complete), "order_confident": bool(self.order_confident),
            "has_conflict": bool(self.has_conflict), "manual": bool(self.manual),
            "training_ok": bool(self.training_ok), "check_passed": bool(self.check_passed),
            "auto_applicable": bool(self.auto_applicable),
            "status": self.status, "confidence": self.confidence,
            "coverage": _jsonable(self.coverage), "changed": _jsonable(self.changed),
            "channels": [_jsonable(c) for c in self.channels],
            "manual_review": [_jsonable(c) for c in self.manual_review],
            "alternatives": [_jsonable(a) for a in self.alternatives],
            "reasons": list(self.reasons), "guidance": list(self.guidance),
            "baseline": _jsonable(self.baseline), "evidence": _jsonable(self.evidence),
            "check": check_summary,
            "training_run_ids": list(self.training_run_ids),
            "training_end_frame_no": int(self.training_end_frame_no),
            "training_start_frame_no": int(self.training_start_frame_no),
            "absolute_pins_inferred": False,
            "coordinate_note": ("axis_swap=False: S[row_to_sensor[r]-1, col_to_sensor[c]-1]=D[r,c]; "
                                "axis_swap=True: S[col_to_sensor[c]-1, row_to_sensor[r]-1]=D[r,c]; all arrays 1-based unless suffixed 0"),
        }

    def mapping_dict(self) -> dict:
        return self.to_dict()


def _finalize_candidate(cand: WiringCandidate) -> WiringCandidate:
    """ZH: 根据训练证据、候选指纹与独立核对结果重算可应用性/状态/原因/指引。
    EN: Recompute applicability/status/reasons/guidance from training evidence, candidate
    fingerprint and the independent check result."""
    check = cand.check
    if isinstance(check, dict):
        try:
            check = CheckResult.from_dict(check)
        except Exception:
            check = None
    good_check = bool(isinstance(check, CheckResult) and check.passed and
                      check.candidate_fingerprint == cand.fingerprint() and check.independent)
    training_ok = bool(cand.training_ok and cand.mapping_complete and not cand.has_conflict
                       and cand.axis_state in ("normal", "swapped") and not cand.size_provisional)
    unused_pending = bool(cand.unused_required and not cand.unused_confirmed)
    auto = bool(training_ok and good_check and (not cand.axis_swap or cand.axis_swap_confirmed)
                and not unused_pending)
    reasons = list(cand.base_reasons)
    guidance = list(cand.base_guidance)
    if cand.has_conflict:
        if "merge_conflict" not in reasons:
            reasons.append("merge_conflict")
        if "retry_axis" not in guidance:
            guidance.append("retry_axis")
    if cand.has_conflict or not cand.mapping_complete:
        if "mapping_incomplete" not in reasons and not cand.mapping_complete:
            reasons.append("mapping_incomplete")
    if cand.axis_swap and not cand.axis_swap_confirmed:
        if "axis_swap_unconfirmed" not in reasons:
            reasons.append("axis_swap_unconfirmed")
        if "confirm_axis_swap" not in guidance:
            guidance.append("confirm_axis_swap")
    if cand.size_provisional:
        if "size_provisional" not in reasons:
            reasons.append("size_provisional")
        if "confirm_sensor_size" not in guidance:
            guidance.append("confirm_sensor_size")
        if "manual_review" not in guidance:
            guidance.append("manual_review")
    if unused_pending:
        # ZH: 未知活动集合时必须由用户确认未接通道，绝不静默把未响应的 3 根定为未接。
        # EN: With an unknown active set the user must confirm unused channels; the 3 silent
        # lines are never silently declared unused.
        if "unused_unconfirmed" not in reasons:
            reasons.append("unused_unconfirmed")
        if "confirm_unused_channels" not in guidance:
            guidance.append("confirm_unused_channels")
    elif cand.unused_required and cand.unused_confirmed and "confirm_unused_channels" in guidance:
        guidance = [g for g in guidance if g != "confirm_unused_channels"]
    if not good_check:
        if isinstance(check, CheckResult) and check.candidate_fingerprint != cand.fingerprint():
            if "check_required" not in reasons:
                reasons.append("check_required")
            if "run_l_check" not in guidance:
                guidance.append("run_l_check")
        elif isinstance(check, CheckResult) and not check.passed:
            if "check_failed" not in reasons:
                reasons.append("check_failed")
            if "redo_check" not in guidance:
                guidance.append("redo_check")
        else:
            if "check_required" not in reasons:
                reasons.append("check_required")
            if "run_l_check" not in guidance:
                guidance.append("run_l_check")
    if not cand.mapping_complete and "manual_review" not in guidance:
        guidance.append("manual_review")
    if any(c.get("status") != STATUS_CONFIRMED for c in cand.channels) and "manual_review" not in guidance and training_ok:
        guidance.append("manual_review")
    # status / confidence class (never fake probabilities) | ZH: 状态与置信类别（绝不伪造百分比）
    if cand.axis_state in ("conflict", "ambiguous", "undetermined") or any(
            b in ("multiple_contacts", "backtrack", "axis_ambiguous", "axis_undetermined", "axis_conflict",
                  "merge_conflict") for b in cand.base_reasons):
        status = STATUS_REJECTED
    elif not cand.mapping_complete:
        status = STATUS_MISSING
    elif auto:
        status = STATUS_CONFIRMED
    else:
        status = STATUS_REVIEW
    if auto:
        confidence = STATUS_CONFIRMED
    elif cand.mapping_complete and not cand.has_conflict:
        confidence = STATUS_REVIEW
    else:
        confidence = "insufficient"
    if auto:
        guidance = []
    reasons = list(dict.fromkeys(reasons))
    guidance = list(dict.fromkeys(guidance))
    return replace(cand, check=check, check_passed=bool(good_check), training_ok=training_ok,
                   auto_applicable=auto, status=status, confidence=confidence,
                   reasons=tuple(reasons), guidance=tuple(guidance))


def candidate_set_check(cand: WiringCandidate, check: Optional["CheckResult"]) -> WiringCandidate:
    "ZH: 绑定/清除独立核对结果并重算状态。 EN: Bind/clear the independent check result and recompute status."
    return _finalize_candidate(replace(cand, check=check))


def candidate_set_axis_swap_confirmed(cand: WiringCandidate, confirmed: bool) -> WiringCandidate:
    "ZH: 用户确认/取消整组轴互换并重算状态。 EN: User confirms/cancels whole-axis swap and status is recomputed."
    return _finalize_candidate(replace(cand, axis_swap_confirmed=bool(confirmed)))


def candidate_set_unused_confirmed(cand: WiringCandidate, confirmed: bool) -> WiringCandidate:
    "ZH: 用户确认/撤销“未接通道清单”并重算状态；仅未知活动集合需要确认。 EN: User confirms/revokes the unused-channel list and status is recomputed; only unknown active sets require it."
    return _finalize_candidate(replace(cand, unused_confirmed=bool(confirmed)))


def _channel_from_mapping(group: str, board: int, target: Optional[int], axis: str) -> dict:
    prefix = "R" if group == GROUP_ROW else "C"
    status = STATUS_CONFIRMED if target is not None else STATUS_MISSING
    return {
        "board": int(board), "board_label": f"{prefix}{int(board)}", "group": group, "axis": axis,
        "target": target, "status": status, "reasons": [] if target is not None else ["not_detected"],
        "snr": None, "peak": None, "centroid_s": None, "centroid_frames": None,
        "onset_s": None, "offset_s": None, "active_frames": 0, "width_frames": 0,
        "eff_width_frames": None, "spacing_prev_frames": None, "spacing_next_frames": None,
        "detected": target is not None, "manual": True,
    }


def _orders_from_mapping(row_map: Sequence, col_map: Sequence, axis_swap: bool) -> tuple[tuple, tuple, Optional[str], Optional[str]]:
    """ZH: 由映射求正/反向排列：返回 (水平方向空间顺序, 垂直方向空间顺序, 水平组, 垂直组)。
    正常轴：水平=板端列、垂直=板端行；轴互换：水平=板端行、垂直=板端列。
    EN: Derive forward/reverse orders from a mapping: returns (horizontal spatial order,
    vertical spatial order, horizontal group, vertical group).  Normal: horizontal = board
    cols, vertical = board rows; swapped: horizontal = board rows, vertical = board cols."""
    if not axis_swap:
        hr = _invert_perm(row_map, len(row_map))
        hc = _invert_perm(col_map, len(col_map))
        order_h = tuple(int(v) for v in hc if v is not None)
        order_v = tuple(int(v) for v in hr if v is not None)
        return order_h, order_v, GROUP_COL, GROUP_ROW
    # swapped: row_map maps board rows -> sensor cols; col_map maps board cols -> sensor rows.
    hr = _invert_perm(row_map, len(row_map))
    hc = _invert_perm(col_map, len(col_map))
    order_h = tuple(int(v) for v in hr if v is not None)
    order_v = tuple(int(v) for v in hc if v is not None)
    return order_h, order_v, GROUP_ROW, GROUP_COL


def _connected_perm_ok(values: Sequence, connected: Sequence, board_len: int, n_sensor: int) -> bool:
    """ZH: 映射数组在已接通道上是否恰为 1..n_sensor 的完整排列、未接位置是否为 None。
    EN: Whether the mapping array is a complete 1..n_sensor permutation on connected channels
    and None on unused channels."""
    if len(values) != board_len or len(connected) != n_sensor:
        return False
    conn = [int(v) for v in connected]
    if len(set(conn)) != len(conn) or any(not (1 <= v <= board_len) for v in conn):
        return False
    conn_set = set(conn)
    seen = []
    for i in range(1, board_len + 1):
        v = values[i - 1]
        if i in conn_set:
            if v is None:
                return False
            seen.append(int(v))
        elif v is not None:
            return False
    return sorted(seen) == list(range(1, n_sensor + 1))


def assemble_candidate(h_result: AxisResult, v_result: AxisResult, *, board_rows: int, board_cols: int,
                       axis_swap_confirmed: bool = False, previous_mapping: Optional[dict] = None,
                       check: Optional["CheckResult"] = None,
                       horizontal_merge: Optional[MergeResult] = None,
                       vertical_merge: Optional[MergeResult] = None,
                       baseline_report: Optional[dict] = None,
                       config: Optional[GestureConfig] = None,
                       training_start_frame_no: int = 0,
                       policy: Optional[ConnectionPolicy] = None,
                       unused_confirmed: bool = False,
                       target_rows: Optional[int] = None,
                       target_cols: Optional[int] = None) -> WiringCandidate:
    """ZH: 由横/竖两次识别结果组装自包含候选。轴一致性：横划观测列组、竖划观测行组 ->
    正常轴；横划观测行组、竖划观测列组 -> 整组轴互换候选（需用户确认）；其余 -> 轴冲突。
    轴互换时传感器尺寸交换为 (board_cols, board_rows)。
    EN: Assemble a self-contained candidate from horizontal/vertical results.  Axis
    consistency: horizontal observes cols and vertical observes rows -> normal; horizontal
    observes rows and vertical observes cols -> whole-axis swap candidate (user
    confirmation required); otherwise axis conflict.  With swap, sensor dimensions become
    (board_cols, board_rows)."""
    cfg = config or DEFAULT_CONFIG
    h_group = h_result.along_group
    v_group = v_result.along_group
    h_map_eff = list(h_result.mapping)
    v_map_eff = list(v_result.mapping)
    h_order_eff = list(h_result.order)
    v_order_eff = list(v_result.order)
    has_conflict = False
    alternatives: list[dict] = []
    merge_notes = {}
    base_reasons: list[str] = []
    base_guidance: list[str] = []
    h_ok_eff = bool(h_result.auto_ok)
    v_ok_eff = bool(v_result.auto_ok)

    for tag, result, merge, order_eff, map_eff in (
            (AXIS_HORIZONTAL, h_result, horizontal_merge, h_order_eff, h_map_eff),
            (AXIS_VERTICAL, v_result, vertical_merge, v_order_eff, v_map_eff)):
        # tie alternatives from the single run survive into the candidate | ZH: 单次划动的并列备选保留
        for alt_order in result.alternatives:
            alt_map = list(_mapping_for_order(alt_order, len(alt_order)))
            alternatives.append({"axis": tag, "source": "tie", "order": [int(x) for x in alt_order],
                                 "mapping": [None if v is None else int(v) for v in alt_map]})
        if merge is not None:
            merge_notes[tag] = merge.to_dict()
            if merge.status == "agree":
                merged_map = list(merge.mapping)
                for i, val in enumerate(merged_map):
                    if val is not None:
                        map_eff[i] = int(val)
                order_eff[:] = [int(x) for x in merge.order]
                h_ok_eff = bool(h_ok_eff and merge.confident) if tag == AXIS_HORIZONTAL else h_ok_eff
                v_ok_eff = bool(v_ok_eff and merge.confident) if tag == AXIS_VERTICAL else v_ok_eff
                for code in merge.reasons:
                    base_reasons.append(code)
            elif merge.status == "conflict":
                has_conflict = True
                base_reasons.append("merge_conflict")
                for alt_order in merge.candidates:
                    alt_map = list(_mapping_for_order(alt_order, len(alt_order)))
                    if alt_order == tuple(order_eff) and alt_map == list(map_eff):
                        continue
                    alternatives.append({"axis": tag, "source": "merge_conflict",
                                         "order": [int(x) for x in alt_order],
                                         "mapping": [None if v is None else int(v) for v in alt_map]})
                h_ok_eff = False if tag == AXIS_HORIZONTAL else h_ok_eff
                v_ok_eff = False if tag == AXIS_VERTICAL else v_ok_eff
                base_guidance.extend(["retry_axis", "manual_review"])
            else:
                h_ok_eff = False if tag == AXIS_HORIZONTAL else h_ok_eff
                v_ok_eff = False if tag == AXIS_VERTICAL else v_ok_eff
                for code in merge.reasons:
                    base_reasons.append(code)
                base_guidance.extend(merge.guidance)

    # axis consistency | ZH: 轴一致性
    # ZH: 13 小阵列：连接策略给出板端原始尺寸、目标传感器尺寸与已知/未知活动通道集合。
    # 未知集合时按两轴检测结果生成“疑似已接/未接”，并标记需要用户确认（绝不静默选最强 N 根）。
    # EN: 13 small array: the policy carries raw board size, target sensor size and known/unknown
    # active channel sets.  With an unknown set, per-axis detections yield candidate connected /
    # unused channels and are flagged for explicit user confirmation (the strongest N are never
    # silently chosen).
    if policy is not None and not isinstance(policy, ConnectionPolicy):
        try:
            policy = build_connection_policy(board_rows, board_cols, **dict(policy))
        except Exception:
            policy = None
    if policy is None:
        policy = build_connection_policy(board_rows, board_cols, target_rows=target_rows, target_cols=target_cols)
    target_r = policy.target_rows if policy.target_rows is not None else target_rows
    target_c = policy.target_cols if policy.target_cols is not None else target_cols

    def _expected_conn(result: AxisResult) -> tuple:
        exp = tuple(int(x) for x in (result.expected_connected or ()))
        if not exp:
            exp = tuple(i + 1 for i, v in enumerate(result.mapping) if v is not None)
        return exp

    if h_group is None or v_group is None:
        axis_state = "ambiguous" if (h_result.axis_label == "ambiguous" or v_result.axis_label == "ambiguous") else "undetermined"
        axis_swap = False
        conn_r = tuple(policy.connected_rows) if policy.connected_rows is not None else _expected_conn(v_result)
        conn_c = tuple(policy.connected_cols) if policy.connected_cols is not None else _expected_conn(h_result)
        sensor_rows = int(target_r) if target_r is not None else (board_rows if not conn_r else len(conn_r))
        sensor_cols = int(target_c) if target_c is not None else (board_cols if not conn_c else len(conn_c))
        row_map: list = [None] * board_rows
        col_map: list = [None] * board_cols
        base_reasons.append("axis_ambiguous" if axis_state == "ambiguous" else "axis_undetermined")
        base_guidance.extend(["swipe_along_midline", "retry_swipe"])
    elif h_group == GROUP_COL and v_group == GROUP_ROW:
        axis_state = "normal"
        axis_swap = False
        conn_r = tuple(policy.connected_rows) if policy.connected_rows is not None else _expected_conn(v_result)
        conn_c = tuple(policy.connected_cols) if policy.connected_cols is not None else _expected_conn(h_result)
        sensor_rows = int(target_r) if target_r is not None else len(conn_r)
        sensor_cols = int(target_c) if target_c is not None else len(conn_c)
        row_map = list(v_map_eff)
        col_map = list(h_map_eff)
    elif h_group == GROUP_ROW and v_group == GROUP_COL:
        axis_state = "swapped"
        axis_swap = True
        conn_r = tuple(policy.connected_rows) if policy.connected_rows is not None else _expected_conn(h_result)
        conn_c = tuple(policy.connected_cols) if policy.connected_cols is not None else _expected_conn(v_result)
        sensor_rows = int(target_r) if target_r is not None else len(conn_c)
        sensor_cols = int(target_c) if target_c is not None else len(conn_r)
        row_map = list(h_map_eff)
        col_map = list(v_map_eff)
    else:
        axis_state = "conflict"
        axis_swap = False
        conn_r = tuple(policy.connected_rows) if policy.connected_rows is not None else ()
        conn_c = tuple(policy.connected_cols) if policy.connected_cols is not None else ()
        sensor_rows = int(target_r) if target_r is not None else (board_rows if not conn_r else len(conn_r))
        sensor_cols = int(target_c) if target_c is not None else (board_cols if not conn_c else len(conn_c))
        row_map = [None] * board_rows
        col_map = [None] * board_cols
        base_reasons.append("axis_conflict")
        base_guidance.extend(["retry_axis", "manual_review"])

    conn_r = tuple(sorted(int(v) for v in conn_r))
    conn_c = tuple(sorted(int(v) for v in conn_c))
    unused_r = tuple(i + 1 for i in range(board_rows) if (i + 1) not in set(conn_r))
    unused_c = tuple(j + 1 for j in range(board_cols) if (j + 1) not in set(conn_c))
    # Clean maps: only connected positions may carry a sensor index.
    row_clean = [None] * board_rows
    col_clean = [None] * board_cols
    conn_r_set, conn_c_set = set(conn_r), set(conn_c)
    for i in range(min(board_rows, len(row_map))):
        if (i + 1) in conn_r_set and row_map[i] is not None:
            row_clean[i] = int(row_map[i])
    for j in range(min(board_cols, len(col_map))):
        if (j + 1) in conn_c_set and col_map[j] is not None:
            col_clean[j] = int(col_map[j])
    row_map, col_map = row_clean, col_clean

    mapping_complete = False
    if axis_state in ("normal", "swapped"):
        if axis_swap:
            ok_r = _connected_perm_ok(row_map, conn_r, board_rows, len(conn_r))
            ok_c = _connected_perm_ok(col_map, conn_c, board_cols, len(conn_c))
            dims_ok = (sensor_cols == len(conn_r) and sensor_rows == len(conn_c))
        else:
            ok_r = _connected_perm_ok(row_map, conn_r, board_rows, len(conn_r))
            ok_c = _connected_perm_ok(col_map, conn_c, board_cols, len(conn_c))
            dims_ok = (sensor_rows == len(conn_r) and sensor_cols == len(conn_c))
        mapping_complete = bool(ok_r and ok_c and dims_ok)
        if not mapping_complete:
            base_reasons.append("mapping_incomplete")
            base_guidance.append("manual_review")
    else:
        base_reasons.append("mapping_incomplete")
        base_guidance.append("manual_review")

    row_to_sensor = tuple(None if v is None else int(v) for v in row_map)
    col_to_sensor = tuple(None if v is None else int(v) for v in col_map)
    size_provisional = bool(
        (target_r is None or target_c is None)
        and (policy.connected_rows is None or policy.connected_cols is None)
        and not policy.full_board
    ) or bool(h_result.size_provisional or v_result.size_provisional)
    unused_required = bool(
        h_result.unused_required or v_result.unused_required
        or policy.connected_rows is None or policy.connected_cols is None
    )
    unused_confirmed_eff = bool(unused_confirmed or not unused_required)
    if unused_required:
        base_guidance.append("confirm_unused_channels")
    if size_provisional:
        if "size_provisional" not in base_reasons:
            base_reasons.append("size_provisional")
        base_guidance.extend(["confirm_sensor_size", "manual_review"])

    # collect axis blockers / guidance | ZH: 汇总训练阻断与指引
    for tag, result in ((AXIS_HORIZONTAL, h_result), (AXIS_VERTICAL, v_result)):
        for b in result.blockers:
            if b not in base_reasons:
                base_reasons.append(b)
        for g in result.guidance:
            if g not in base_guidance:
                base_guidance.append(g)
        if result.status != STATUS_CONFIRMED:
            redo = "redo_horizontal" if tag == AXIS_HORIZONTAL else "redo_vertical"
            if redo not in base_guidance:
                base_guidance.append(redo)
    # channels | ZH: 通道列表（先横后竖；组标签反映板端组）
    channels: list[dict] = []
    for tag, result, group, map_eff in (
            (AXIS_HORIZONTAL, h_result, h_group, h_map_eff),
            (AXIS_VERTICAL, v_result, v_group, v_map_eff)):
        for ch in result.channels:
            c = dict(ch)
            c = _jsonable(c)
            board = int(c.get("board", 0))
            target = None
            if mapping_complete and group is not None:
                tgt_map = map_eff
                if 1 <= board <= len(tgt_map):
                    target = tgt_map[board - 1]
            c["target"] = None if target is None else int(target)
            c["axis"] = tag
            # Under normal axis: horizontal -> sensor cols, vertical -> sensor rows.
            # Under swapped axis: horizontal (board rows) -> sensor cols, vertical (board cols) -> sensor rows.
            # In both cases the horizontal sweep identifies sensor columns and vertical identifies sensor rows.
            c["target_label"] = None if target is None else (("C" if tag == AXIS_HORIZONTAL else "R") + str(int(target)))
            channels.append(c)
    manual_review = tuple(
        {"axis": c.get("axis"), "board": c.get("board"), "board_label": c.get("board_label"),
         "group": c.get("group"), "target": c.get("target"), "target_label": c.get("target_label"),
         "status": c.get("status"), "reasons": list(c.get("reasons", []))}
        for c in channels
        if c.get("status") not in (STATUS_CONFIRMED, "unused")
        or (c.get("target") is None and c.get("status") != "unused" and c.get("connected", True))
    )
    unused_channels = tuple(
        {"axis": c.get("axis"), "board": c.get("board"), "board_label": c.get("board_label"),
         "group": c.get("group"), "status": c.get("status"), "reasons": list(c.get("reasons", []))}
        for c in channels if c.get("status") in ("unused", "unresolved") or c.get("connected") is False
    )
    order_confident = bool(h_result.axis_label in ("normal", "swapped_candidate") and
                           v_result.axis_label in ("normal", "swapped_candidate") and
                           not h_result.alternatives and not v_result.alternatives and
                           not has_conflict and not any(
                               b in ("ambiguous_order", "spacing", "synchronized", "merge_conflict") for b in base_reasons))
    training_ok = bool(axis_state in ("normal", "swapped") and mapping_complete and h_ok_eff and v_ok_eff
                       and not has_conflict and not any(b in HARD_BLOCKERS for b in base_reasons)
                       and not size_provisional)
    if not training_ok and "manual_review" not in base_guidance:
        base_guidance.append("manual_review")
    if not h_ok_eff and "redo_horizontal" not in base_guidance:
        base_guidance.append("redo_horizontal")
    if not v_ok_eff and "redo_vertical" not in base_guidance:
        base_guidance.append("redo_vertical")
    if training_ok and "run_l_check" not in base_guidance:
        base_guidance.append("run_l_check")

    candidate = WiringCandidate(
        board_rows=int(board_rows), board_cols=int(board_cols),
        sensor_rows=int(sensor_rows), sensor_cols=int(sensor_cols),
        connected_rows=conn_r, connected_cols=conn_c,
        unused_rows=unused_r, unused_cols=unused_c,
        unused_required=unused_required, unused_confirmed=unused_confirmed_eff,
        size_provisional=size_provisional,
        axis_swap=bool(axis_swap), axis_state=axis_state,
        axis_swap_confirmed=bool(axis_swap_confirmed) if axis_swap else True,
        row_to_sensor=row_to_sensor, col_to_sensor=col_to_sensor,
        order_horizontal=tuple(int(x) for x in h_order_eff),
        order_vertical=tuple(int(x) for x in v_order_eff),
        order_horizontal_group=h_group, order_vertical_group=v_group,
        mapping_complete=mapping_complete, order_confident=order_confident,
        has_conflict=has_conflict, training_ok=training_ok, manual=False,
        coverage={
            "horizontal": {"detected": int(h_result.coverage[0]), "total": int(h_result.coverage[1]),
                           "group": h_group},
            "vertical": {"detected": int(v_result.coverage[0]), "total": int(v_result.coverage[1]),
                         "group": v_group},
        },
        channels=tuple(channels), manual_review=manual_review, alternatives=tuple(alternatives),
        changed={}, baseline=_baseline_summary(baseline_report),
        evidence={
            "horizontal": h_result.evidence, "vertical": v_result.evidence,
            "axis": {"state": axis_state, "horizontal_group": h_group, "vertical_group": v_group,
                     "horizontal_axis_label": h_result.axis_label, "vertical_axis_label": v_result.axis_label},
            "merges": merge_notes,
            "connection": {"policy": policy.to_dict(),
                           "connected_rows": list(conn_r), "connected_cols": list(conn_c),
                           "unused_rows": list(unused_r), "unused_cols": list(unused_c),
                           "unused_required": bool(unused_required),
                           "unused_confirmed": bool(unused_confirmed_eff),
                           "size_provisional": bool(size_provisional),
                           "unused_channels": [int(x.get("board", 0)) for x in unused_channels]},
            "input": "raw per-frame R16 codes; no GUI cache, no truth, no absolute FPC pins",
            "absolute_pins_inferred": False,
            "sensor_frame": "user-agreed top-left convention (bypasses user mapping and view rotation during capture)",
        },
        check=check,
        training_run_ids=tuple(int(x) for x in (h_result.run_id, v_result.run_id)),
        training_end_frame_no=int(max(h_result.run_end_frame_no, v_result.run_end_frame_no)),
        training_start_frame_no=int(min(h_result.run_start_frame_no, v_result.run_start_frame_no, training_start_frame_no)),
        created_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        base_reasons=tuple(dict.fromkeys(base_reasons)), base_guidance=tuple(dict.fromkeys(base_guidance)),
    )
    candidate = replace(candidate, changed=compute_changed(candidate, previous_mapping))
    return _finalize_candidate(candidate)


def _baseline_summary(report: Optional[dict]) -> dict:
    "ZH: 基线报告的紧凑摘要（用于候选证据，不含全部原始数组）。 EN: Compact baseline report summary for candidate evidence (no raw arrays)."
    if not isinstance(report, dict):
        return {}
    keep = ("ok", "ready", "frames", "duration_s", "rate_hz", "bad_cells", "bad_lines",
            "over_range_cells", "over_range_ratio", "warnings", "reasons", "guidance",
            "noise_ratio_median", "suspect_pressure_lines")
    return {k: _jsonable(report.get(k)) for k in keep if k in report}


def candidate_from_mapping_dict(doc: dict, *, previous_mapping: Optional[dict] = None,
                                config: Optional[GestureConfig] = None) -> WiringCandidate:
    """ZH: 从手工接线编辑器/候选字典重建候选（用于“手工补齐/人工修正后重做核对”）。
    接受 row_to_sensor / col_to_sensor（一基）或 row_to_sensor0 / col_to_sensor0（零基），
    以及 axis_swap、axis_swap_confirmed、sensor_rows/sensor_cols、connected/unused 集合；
    支持大板接小阵列（未接位置用 None/“unused”表示）；已接通道必须是完整双射，否则抛 ValueError。
    EN: Rebuild a candidate from a manual wiring editor / candidate dict (for "fill manually /
    fix and redo the check").  Accepts row_to_sensor / col_to_sensor (1-based) or
    row_to_sensor0 / col_to_sensor0 (0-based), plus axis_swap, axis_swap_confirmed,
    sensor_rows/sensor_cols and connected/unused sets; supports a small array on a larger
    board (unused positions are None or "unused").  Connected channels must form a complete
    bijection or ValueError is raised."""
    if not isinstance(doc, dict):
        raise ValueError("manual candidate must be an object")
    try:
        board_rows = int(doc.get("board_rows"))
        board_cols = int(doc.get("board_cols"))
    except Exception as exc:
        raise ValueError("manual candidate needs board_rows/board_cols") from exc
    if board_rows <= 0 or board_cols <= 0:
        raise ValueError("invalid board dimensions")
    axis_swap = bool(doc.get("axis_swap", False))

    def _map(key: str, key0: str, expected_len: int) -> list:
        if key in doc and doc[key] is not None:
            vals = list(doc[key])
            base = 1
        elif key0 in doc and doc[key0] is not None:
            vals = [None if v is None else int(v) + 1 for v in doc[key0]]
            base = 0
        else:
            raise ValueError(f"manual candidate missing {key}")
        if len(vals) != expected_len:
            raise ValueError(f"{key} length {len(vals)} != {expected_len}")
        out = []
        for v in vals:
            if v is None:
                out.append(None)
                continue
            if isinstance(v, str) and v.strip().lower() in ("", "unused", "none", "null", "-"):
                out.append(None)
                continue
            iv = int(v)
            if iv <= 0:
                raise ValueError(f"{key} value {iv} must be positive")
            out.append(iv)
        vals_nonnull = [int(v) for v in out if v is not None]
        n_conn = len(vals_nonnull)
        if not vals_nonnull or sorted(vals_nonnull) != list(range(1, n_conn + 1)):
            raise ValueError(f"{key} connected values must be a complete bijection of 1..{n_conn}")
        return out

    # Normal: row -> sensor rows, col -> sensor cols.
    # Swapped: row -> sensor cols, col -> sensor rows.
    row_map = _map("row_to_sensor", "row_to_sensor0", board_rows)
    col_map = _map("col_to_sensor", "col_to_sensor0", board_cols)
    connected_rows = tuple(i + 1 for i, v in enumerate(row_map) if v is not None)
    connected_cols = tuple(j + 1 for j, v in enumerate(col_map) if v is not None)
    unused_rows = tuple(i + 1 for i, v in enumerate(row_map) if v is None)
    unused_cols = tuple(j + 1 for j, v in enumerate(col_map) if v is None)
    n_r, n_c = len(connected_rows), len(connected_cols)
    sensor_rows = n_c if axis_swap else n_r
    sensor_cols = n_r if axis_swap else n_c
    for key, expected in (("sensor_rows", sensor_rows), ("sensor_cols", sensor_cols)):
        if key in doc and doc[key] is not None and int(doc[key]) != expected:
            raise ValueError(f"{key}={doc[key]} does not match connected-channel counts ({expected})")
    # explicit unused/connected lists must agree with the mapping arrays | ZH: 显式清单须与数组一致
    for key, actual in (("connected_rows", connected_rows), ("connected_cols", connected_cols),
                        ("unused_rows", unused_rows), ("unused_cols", unused_cols)):
        if key in doc and doc[key] is not None:
            given = tuple(sorted(int(v) for v in doc[key]))
            if given != actual:
                raise ValueError(f"{key} {list(given)} disagrees with mapping arrays {list(actual)}")
    unused_required = bool(doc.get("unused_required", False))
    if "unused_confirmed" in doc and doc["unused_confirmed"] is not None:
        unused_confirmed = bool(doc["unused_confirmed"])
    else:
        unused_confirmed = not unused_required
    size_provisional = bool(doc.get("size_provisional", False))
    order_h, order_v, h_group, v_group = _orders_from_mapping(row_map, col_map, axis_swap)
    channels = []

    def _mapped_channel(group: str, board: int, target, axis: str):
        c = _channel_from_mapping(group, board, target, axis)
        c["connected"] = True
        c["target_label"] = None if target is None else (
            ("C" if (axis == AXIS_HORIZONTAL) else "R") + str(int(target)))
        return c

    def _unused_channel(group: str, board: int, axis: str):
        c = _channel_from_mapping(group, board, None, axis)
        c.update({"status": "unused", "reasons": ["unused"], "connected": False,
                  "detected": False, "manual": True, "target_label": None})
        return c

    if not axis_swap:
        for j in range(board_cols):
            if col_map[j] is None:
                channels.append(_unused_channel(GROUP_COL, j + 1, AXIS_HORIZONTAL))
            else:
                channels.append(_mapped_channel(GROUP_COL, j + 1, col_map[j], AXIS_HORIZONTAL))
        for i in range(board_rows):
            if row_map[i] is None:
                channels.append(_unused_channel(GROUP_ROW, i + 1, AXIS_VERTICAL))
            else:
                channels.append(_mapped_channel(GROUP_ROW, i + 1, row_map[i], AXIS_VERTICAL))
    else:
        for i in range(board_rows):
            if row_map[i] is None:
                channels.append(_unused_channel(GROUP_ROW, i + 1, AXIS_HORIZONTAL))
            else:
                channels.append(_mapped_channel(GROUP_ROW, i + 1, row_map[i], AXIS_HORIZONTAL))
        for j in range(board_cols):
            if col_map[j] is None:
                channels.append(_unused_channel(GROUP_COL, j + 1, AXIS_VERTICAL))
            else:
                channels.append(_mapped_channel(GROUP_COL, j + 1, col_map[j], AXIS_VERTICAL))
    cand = WiringCandidate(
        board_rows=board_rows, board_cols=board_cols, sensor_rows=sensor_rows, sensor_cols=sensor_cols,
        connected_rows=connected_rows, connected_cols=connected_cols,
        unused_rows=unused_rows, unused_cols=unused_cols,
        unused_required=unused_required, unused_confirmed=unused_confirmed,
        size_provisional=size_provisional,
        axis_swap=axis_swap, axis_state="swapped" if axis_swap else "normal",
        axis_swap_confirmed=bool(doc.get("axis_swap_confirmed", False)) if axis_swap else True,
        row_to_sensor=tuple(row_map), col_to_sensor=tuple(col_map),
        order_horizontal=order_h, order_vertical=order_v,
        order_horizontal_group=h_group, order_vertical_group=v_group,
        mapping_complete=True, order_confident=True, has_conflict=False, training_ok=True,
        manual=True,
        coverage={"horizontal": {"detected": len(order_h), "total": len(order_h), "group": h_group},
                  "vertical": {"detected": len(order_v), "total": len(order_v), "group": v_group}},
        channels=tuple(channels), manual_review=(), alternatives=(), changed={},
        baseline=_baseline_summary(doc.get("baseline") if isinstance(doc.get("baseline"), dict) else None),
        evidence={"manual": True,
                  "input": "manual wiring editor mapping; independent L-path check required before apply",
                  "absolute_pins_inferred": False},
        check=None, training_run_ids=(), training_end_frame_no=-1, training_start_frame_no=0,
        created_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        base_reasons=("size_provisional",) if size_provisional else (),
        base_guidance=("run_l_check",) + (("confirm_sensor_size", "manual_review") if size_provisional else ()),
    )
    cand = replace(cand, changed=compute_changed(cand, previous_mapping))
    return _finalize_candidate(cand)


# ---------------------------------------------------------------------------
# Independent L-path verification | ZH: 独立非对称 L 形路径核对
# ---------------------------------------------------------------------------
@dataclass
class CheckResult:
    """ZH: 独立核对结果：只有新的一次非对称 L 形划动（左上沿顶边到右上，再沿右边到右下）
    在方向、连续性、端点、拐角热点、跨线跳变、覆盖率与节拍上全部匹配候选映射时才通过。
    EN: Independent check result: passes only when a new asymmetric L-shaped swipe (top-left
    along the top edge to top-right, then down the right edge to bottom-right) matches the
    candidate in direction, continuity, endpoints, corner hot cells, cross-line jumps,
    coverage and pace."""

    passed: bool = False
    independent: bool = False
    candidate_fingerprint: str = ""
    run_id: int = 0
    reasons: tuple = ()
    guidance: tuple = ()
    coverage: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    endpoints: dict = field(default_factory=dict)
    corner: dict = field(default_factory=dict)
    continuity: dict = field(default_factory=dict)
    hot: dict = field(default_factory=dict)
    too_fast: bool = False
    duration: float = 0.0
    target_seconds: Optional[int] = None
    effective_rate: float = 0.0
    contact_frames: int = 0
    local_gap_max: int = 0
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "passed": bool(self.passed), "independent": bool(self.independent),
            "candidate_fingerprint": self.candidate_fingerprint, "run_id": int(self.run_id),
            "reasons": [_jsonable(r) for r in self.reasons], "guidance": list(self.guidance),
            "coverage": _jsonable(self.coverage), "groups": _jsonable(self.groups),
            "endpoints": _jsonable(self.endpoints), "corner": _jsonable(self.corner),
            "continuity": _jsonable(self.continuity), "hot": _jsonable(self.hot),
            "too_fast": bool(self.too_fast), "duration_s": _jnum(self.duration, 4),
            "target_seconds": self.target_seconds, "effective_rate_hz": _jnum(self.effective_rate, 4),
            "contact_frames": int(self.contact_frames), "local_gap_max": int(self.local_gap_max),
            "evidence": _jsonable(self.evidence),
        }

    @classmethod
    def from_dict(cls, doc: dict) -> "CheckResult":
        "ZH: 从字典恢复核对结果（用于候选序列化往返）。 EN: Restore a check result from a dict (for candidate serialization round-trips)."
        return cls(
            passed=bool(doc.get("passed", False)), independent=bool(doc.get("independent", False)),
            candidate_fingerprint=str(doc.get("candidate_fingerprint", "")),
            run_id=int(doc.get("run_id", 0) or 0),
            reasons=tuple(doc.get("reasons", ()) or ()), guidance=tuple(doc.get("guidance", ()) or ()),
            coverage=dict(doc.get("coverage", {}) or {}), groups=dict(doc.get("groups", {}) or {}),
            endpoints=dict(doc.get("endpoints", {}) or {}), corner=dict(doc.get("corner", {}) or {}),
            continuity=dict(doc.get("continuity", {}) or {}), hot=dict(doc.get("hot", {}) or {}),
            too_fast=bool(doc.get("too_fast", False)), duration=float(doc.get("duration_s", 0.0) or 0.0),
            target_seconds=doc.get("target_seconds"), effective_rate=float(doc.get("effective_rate_hz", 0.0) or 0.0),
            contact_frames=int(doc.get("contact_frames", 0) or 0),
            local_gap_max=int(doc.get("local_gap_max", 0) or 0), evidence=dict(doc.get("evidence", {}) or {}),
        )


def _check_failure(reasons: list, guidance: list) -> tuple[list, list]:
    return list(dict.fromkeys(reasons)), list(dict.fromkeys(guidance))


def verify_l_path(run: "AxisRun", candidate: WiringCandidate, baseline: BaselineModel,
                  config: Optional[GestureConfig] = None) -> CheckResult:
    """ZH: 用独立的 L 形核对划动验证候选映射。读取候选映射预测两条边走线在板端通道上的
    期望顺序；以每条线离开接触的时刻（offset）为主序、热点轨迹与区间连续性为辅，
    验证方向、端点、拐角与跨线跳变。训练划动数据绝不可充当核对（返回 check_not_independent）。
    EN: Verify a candidate mapping with an independent L-shaped check swipe.  The candidate
    predicts the expected board-channel order on both edges; per-line offset times are the
    primary order, supported by hot-cell traces and interval continuity, verifying
    direction, endpoints, corners and cross-line jumps.  Training runs can never serve as
    the check (check_not_independent)."""
    cfg = config or DEFAULT_CONFIG
    reasons: list[dict] = []
    guidance: list[str] = []
    if run is None or run.kind != KIND_CHECK or run.axis != AXIS_CHECK:
        return CheckResult(passed=False, independent=False, candidate_fingerprint=candidate.fingerprint() if candidate else "",
                           run_id=getattr(run, "run_id", 0),
                           reasons=({"code": "check_not_independent", "detail": {"reason": "training_run_or_wrong_kind"}},),
                           guidance=("redo_check",),
                           evidence={"independent": False, "note": "check must be a new independent swipe, not reused training data"})
    independent = True
    train_ids = set(int(x) for x in candidate.training_run_ids)
    if run.run_id in train_ids:
        independent = False
    if candidate.training_end_frame_no >= 0 and run.run_start_frame_no <= candidate.training_end_frame_no:
        independent = False
    if not independent:
        return CheckResult(passed=False, independent=False, candidate_fingerprint=candidate.fingerprint(),
                           run_id=run.run_id,
                           reasons=({"code": "check_not_independent", "detail": {"training_run_ids": sorted(train_ids),
                                                                                 "check_run_id": run.run_id,
                                                                                 "training_end_frame_no": candidate.training_end_frame_no,
                                                                                 "check_start_frame_no": run.run_start_frame_no}},),
                           guidance=("redo_check",),
                           evidence={"independent": False, "note": "reused training frames are not a new swipe"})
    fp = candidate.fingerprint()
    if candidate.has_conflict:
        return CheckResult(passed=False, independent=True, candidate_fingerprint=fp, run_id=run.run_id,
                           reasons=({"code": "candidate_conflict", "detail": {}},),
                           guidance=("redo_check", "manual_review"),
                           evidence={"independent": True})
    if not candidate.mapping_complete or candidate.axis_state not in ("normal", "swapped"):
        return CheckResult(passed=False, independent=True, candidate_fingerprint=fp, run_id=run.run_id,
                           reasons=({"code": "candidate_incomplete", "detail": {}},),
                           guidance=("manual_review", "redo_check"),
                           evidence={"independent": True})
    rows, cols = run.rows, run.cols
    n = int(run.times.size)
    if n == 0:
        return CheckResult(passed=False, independent=True, candidate_fingerprint=fp, run_id=run.run_id,
                           reasons=({"code": "check_coverage", "detail": {"reason": "empty_check_run"}},),
                           guidance=("redo_check",))
    dt = run.dt if run.dt > 0 else (baseline.frame_dt if baseline.frame_dt > 0 else 0.0)
    duration = run.duration
    rate = run.effective_rate
    # ZH: 小阵列核对时长按传感器实际行+列线数（9×9 为 18），不是板端 12×12 的 24。
    # EN: Check duration follows the actual sensor rows + cols (18 for 9x9), not the board's 24.
    s_rows, s_cols = int(candidate.sensor_rows), int(candidate.sensor_cols)
    check_lines = max(1, s_rows + s_cols)
    target = recommended_check_seconds(s_rows, s_cols, rate, cfg) if rate > 0 else None
    too_fast = False
    if target is not None and duration < cfg.too_fast_factor * target:
        too_fast = True
    if n < cfg.min_frames_per_line * check_lines:
        too_fast = True
    if too_fast:
        reasons.append({"code": "check_too_fast", "detail": {"duration_s": _jnum(duration, 3), "target_seconds": target,
                                                             "contact_frames": n, "required_frames": cfg.min_frames_per_line * check_lines}})
        guidance.extend(["slow_down", "redo_check"])
    # build expected board-channel orders for user columns (A) and rows (B)
    axis_swap = bool(candidate.axis_swap)
    if not axis_swap:
        exp_a = _invert_perm(candidate.col_to_sensor, candidate.sensor_cols)
        exp_b = _invert_perm(candidate.row_to_sensor, candidate.sensor_rows)
        group_a, group_b = GROUP_COL, GROUP_ROW
        size_a, size_b = candidate.sensor_cols, candidate.sensor_rows
    else:
        exp_a = _invert_perm(candidate.row_to_sensor, candidate.sensor_cols)
        exp_b = _invert_perm(candidate.col_to_sensor, candidate.sensor_rows)
        group_a, group_b = GROUP_ROW, GROUP_COL
        size_a, size_b = candidate.sensor_cols, candidate.sensor_rows
    if any(v is None for v in exp_a) or any(v is None for v in exp_b) or len(exp_a) != size_a or len(exp_b) != size_b:
        return CheckResult(passed=False, independent=True, candidate_fingerprint=fp, run_id=run.run_id,
                           reasons=({"code": "candidate_incomplete", "detail": {"reason": "expected orders incomplete"}},),
                           guidance=("manual_review", "redo_check"),
                           evidence={"independent": True})
    exp_a = [int(v) for v in exp_a]
    exp_b = [int(v) for v in exp_b]
    # basic axes sanity: expected orders cover only connected board channels of the right group.
    # ZH: 小阵列只核对已接通道（9×9 每轴 9 根）；不能要求等于板端 12 根。
    conn_by_group = {GROUP_COL: set(int(v) for v in candidate.connected_cols),
                     GROUP_ROW: set(int(v) for v in candidate.connected_rows)}
    dim_a = cols if group_a == GROUP_COL else rows
    dim_b = cols if group_b == GROUP_COL else rows
    if (len(exp_a) != size_a or len(exp_b) != size_b
            or any(not (1 <= b <= dim_a) for b in exp_a) or any(not (1 <= b <= dim_b) for b in exp_b)
            or not set(exp_a) <= conn_by_group[group_a] or not set(exp_b) <= conn_by_group[group_b]
            or len(set(exp_a)) != len(exp_a) or len(set(exp_b)) != len(exp_b)):
        return CheckResult(passed=False, independent=True, candidate_fingerprint=fp, run_id=run.run_id,
                           reasons=({"code": "candidate_incomplete", "detail": {"reason": "expected order length mismatch"}},),
                           guidance=("manual_review", "redo_check"),
                           evidence={"independent": True})

    series = {GROUP_ROW: run.row_s, GROUP_COL: run.col_s}
    line_noises = {GROUP_ROW: baseline.row_line_noise, GROUP_COL: baseline.col_line_noise}
    metrics_by_group: dict = {}
    for g in (GROUP_ROW, GROUP_COL):
        entries = []
        for j in range(rows if g == GROUP_ROW else cols):
            m = _channel_metrics(series[g][:, j], run.times, dt, float(line_noises[g][j]), cfg)
            m["board"] = j + 1
            entries.append(m)
        metrics_by_group[g] = entries

    # dropped frames / local gaps inside contact | ZH: 核对划动内的局部掉帧
    gaps = run.gaps_before
    missing_before = np.maximum(np.asarray(gaps, dtype=np.int64) - 1, 0)
    local_gap_max = int(missing_before.max()) if missing_before.size else 0
    if local_gap_max >= 2 or run.overflow:
        reasons.append({"code": "check_local_gap", "detail": {"max_missing_frames": local_gap_max, "overflow": bool(run.overflow)}})
        guidance.extend(["check_link", "redo_check"])
    if run.finish_reason and run.finish_reason not in ("released", "ended"):
        reasons.append({"code": "check_continuity", "detail": {"finish_reason": run.finish_reason}})
        guidance.append("redo_check")

    contact_start_t = float(run.times[0])
    contact_end_t = float(run.times[-1])
    tol_t = cfg.endpoint_tolerance_frames * dt
    tie_tol_t = cfg.tie_frames * dt
    segment_frames_a = max(1.0, n * size_a / max(1, size_a + size_b))
    segment_frames_b = max(1.0, n * size_b / max(1, size_a + size_b))
    coverage_out: dict = {}
    groups_out: dict = {}
    endpoints_out: dict = {}
    continuity_out: dict = {}
    hot_out: dict = {}
    endpoints_fail: list[str] = []
    continuity_fail: list[str] = []
    order_fail = False
    hot_fail = False
    coverage_fail = False
    gap_support_missing: list[str] = []

    # active masks per group for support & corner checks | ZH: 活跃区间掩码
    active_masks: dict = {}
    for g, exp, gsize in ((group_a, exp_a, size_a), (group_b, exp_b, size_b)):
        entries = metrics_by_group[g]
        emap = {e["board"]: e for e in entries}
        masks = {}
        for board in exp:
            e = emap[board]
            masks[board] = series[g][:, board - 1] > max(e["threshold"], 0.0)
        active_masks[g] = masks

    for tag, g, exp, gsize, seg_frames in (("A", group_a, exp_a, size_a, segment_frames_a),
                                           ("B", group_b, exp_b, size_b, segment_frames_b)):
        entries = metrics_by_group[g]
        emap = {e["board"]: e for e in entries}
        missing = [b for b in exp if not emap[b]["detected"]]
        detected_n = len(exp) - len(missing)
        axis_name = "cols" if tag == "A" else "rows"
        coverage_out[axis_name] = {"detected": detected_n, "total": len(exp), "group": g,
                                   "missing_boards": missing}
        grp = {"group": g, "tag": tag, "expected": exp, "missing": missing,
               "detected": detected_n, "total": len(exp)}
        if missing:
            coverage_fail = True
            reasons.append({"code": "check_coverage", "detail": {"group": g, "axis": axis_name, "missing_boards": missing}})
            if tag == "A":
                guidance.extend(["check_path_edges", "redo_check"])
            else:
                guidance.extend(["check_path_edges", "redo_check"])
        # full-series weighted track centroid + low-threshold support masks | ZH: 全程加权时间重心与低门限支撑区间
        # ZH: L 形路径边缘通道的活动区间会被拐角/随机增益拉平，因此以整段接触内相对线噪声的
        # 加权时间重心为主序（每根线在接触经过它时出现一次主团，随后被对边保持段拖尾），
        # 支撑区间用低门限（8% 自身峰值）判断端点、连续性和拐角重叠。
        # EN: Near L-path edges, primary active intervals are flattened by the corner and random
        # gains, so ordering uses the full-contact weighted centroid relative to line noise
        # (each line has one main lobe as the contact passes, then a tail from the held edge).
        # Support masks use a low threshold (8% of own peak) for endpoints, continuity and corner.
        track = {}
        sup_on = {}
        sup_off = {}
        sup_masks = {}
        for b in exp:
            e = emap[b]
            arr_b = series[g][:, b - 1]
            noise_b = float(line_noises[g][b - 1])
            base_gate = cfg.line_gate_factor * noise_b
            w = np.maximum(arr_b - base_gate, 0.0)
            track[b] = float((w * run.times).sum() / w.sum()) if float(w.sum()) > 0 else float(e["centroid"])
            sup_thr = max(base_gate, 0.08 * max(float(e["peak"]), 1e-12))
            mask = arr_b > sup_thr
            sup_masks[b] = mask
            idxs = np.where(mask)[0]
            if idxs.size:
                sup_on[b] = float(run.times[int(idxs[0])])
                sup_off[b] = float(run.times[int(idxs[-1])])
            else:
                sup_on[b] = float("inf")
                sup_off[b] = float("-inf")
        active_masks[g] = sup_masks
        det_boards = [b for b in exp if emap[b]["detected"]]
        observed = sorted(det_boards, key=lambda b: (track[b], b))
        grp["observed_track_order"] = observed
        grp["track_centroid_s"] = {str(b): _jnum(track[b], 4) for b in exp}
        grp["track_centroid_frames"] = [_jnum(track[b] / dt if dt > 0 else 0.0, 2) for b in exp]
        grp["reversed"] = bool(len(det_boards) == len(exp) and observed == list(reversed(exp)))
        if len(det_boards) == len(exp):
            inv_all = [[exp[i], exp[j]] for i in range(len(exp)) for j in range(i + 1, len(exp))
                       if track[exp[j]] < track[exp[i]] - tie_tol_t]
            grp["inversions"] = inv_all
            if inv_all:
                order_fail = True
                if grp["reversed"]:
                    reasons.append({"code": "check_axis_reversed", "detail": {"group": g, "axis": axis_name,
                                                                              "expected": exp, "observed": observed}})
                    guidance.extend(["check_path_direction", "redo_horizontal" if tag == "A" else "redo_vertical"])
                else:
                    reasons.append({"code": "check_order", "detail": {"group": g, "axis": axis_name,
                                                                      "inversions": inv_all[:12],
                                                                      "expected": exp, "observed": observed}})
                    guidance.extend(["redo_check", "manual_review"])
            # track-centroid spacing | ZH: 全程重心相邻间距（同时检验核对节拍是否足够慢）
            tdiff = [(track[exp[i + 1]] - track[exp[i]]) / dt if dt > 0 else 0.0 for i in range(len(exp) - 1)]
            min_sp = min(tdiff) if tdiff else 0.0
            grp["track_spacing_frames"] = [_jnum(d, 3) for d in tdiff[:16]]
            grp["min_track_spacing_frames"] = _jnum(min_sp, 3)
            if tdiff and min_sp < cfg.min_spacing_frames:
                order_fail = True
                reasons.append({"code": "check_spacing", "detail": {"group": g, "axis": axis_name,
                                                                     "min_spacing_frames": _jnum(min_sp, 3),
                                                                     "required_frames": cfg.min_spacing_frames}})
                guidance.extend(["slow_down", "redo_check"])
        # endpoints | ZH: 端点（起止边线必须在接触首尾仍在响应，使用低门限支撑区间）
        ep = {}
        for b, kind in ((exp[0], "start"), (exp[-1], "end")):
            if b not in sup_masks or not emap[b]["detected"]:
                ep[kind] = {"board": b, "ok": False, "reason": "missing"}
                continue
            if kind == "start":
                ok = sup_on[b] <= contact_start_t + tol_t
            else:
                ok = sup_off[b] >= contact_end_t - tol_t
            ep[kind] = {"board": b, "ok": bool(ok), "support_onset_s": _jnum(sup_on[b], 4),
                        "support_offset_s": _jnum(sup_off[b], 4)}
            if not ok:
                endpoints_fail.append(f"{axis_name}:{kind}:{b}")
        endpoints_out[axis_name] = ep
        if not all(v.get("ok") for v in ep.values()):
            reasons.append({"code": "check_endpoint", "detail": {"group": g, "axis": axis_name, "endpoints": ep}})
            guidance.append("check_path_edges")
        # hot-cell trace | ZH: 热点轨迹
        arr = series[g]
        exp_set = set(exp)
        group_dim = rows if g == GROUP_ROW else cols
        restrict_hot = len(exp_set) < group_dim
        unused_boards = [b for b in range(1, group_dim + 1) if b not in exp_set]
        unexpected = [b for b in unused_boards if emap[b]["detected"]]
        if unexpected:
            # ZH: 未接通道在核对时出现响应——只提示复查，不自动重新绑定。
            # EN: Unused channels responded during the check - ask to recheck, never auto-rebind.
            order_fail = True
            reasons.append({"code": "check_extra", "detail": {"group": g, "axis": axis_name,
                                                               "unused_boards": unexpected}})
            guidance.extend(["check_unused_lines", "manual_review"])
        hot_idx = []
        prev_hot = None
        for t in range(n):
            row = arr[t]
            # ZH: 相邻两线增益接近/基线超量程时 argmax 会在末两线间来回抖；加 6% 滞回，
            # 只有新热点明显超过当前热点才切换，避免把增益抖动误判成方向错误（真实反向仍会从末尾开始）。
            # EN: With close gains or over-range baselines the argmax can flip between the last two
            # lines; a 6% hysteresis only switches when the new hot line clearly exceeds the current
            # one, so gain jitter is not misread as a wrong direction (a real reversal still starts at
            # the far end and fails start/end checks).
            best_b = max(exp, key=lambda b: (float(row[b - 1]), -b))
            best_v = float(row[best_b - 1])
            if prev_hot is not None and best_b != prev_hot and best_v > 0 and 1 <= prev_hot <= row.size:
                cur_v = float(row[prev_hot - 1])
                if cur_v >= 0.94 * best_v:
                    best_b = prev_hot
            prev_hot = best_b
            raw_hot = best_b
            try:
                idx = exp.index(raw_hot)
            except ValueError:
                idx = -1
            hot_idx.append(idx)
        # ZH: 通道增益离散会让相邻线的 argmax 在接触初期抖动（1↔0）；先做 5 帧中值平滑再数倒退，
        # 避免把增益/噪声抖动误判为方向错误；跳变仍用原始轨迹检查。真实反向会让平滑轨迹整体倒退。
        # EN: Channel gain dispersion makes the argmax jitter between adjacent lines early in the
        # contact (1<->0); median-smooth over 5 frames before counting backward steps so gain/noise
        # jitter is not mistaken for a wrong direction; jumps still use the raw trace.  A real
        # reversed path produces a sustained backward trend in the smoothed trace.
        hot_smooth = []
        for t in range(n):
            win = [v for v in hot_idx[max(0, t - 2):min(n, t + 3)] if v >= 0]
            hot_smooth.append(int(round(float(np.median(win)))) if win else -1)
        seq_idx = [x for x in hot_idx if x >= 0]
        raw_steps = [seq_idx[i + 1] - seq_idx[i] for i in range(len(seq_idx) - 1)]
        sm_idx = [x for x in hot_smooth if x >= 0]
        sm_steps = [sm_idx[i + 1] - sm_idx[i] for i in range(len(sm_idx) - 1)]
        jump_limit = max(cfg.check_hot_jump_min, int(math.ceil(cfg.check_hot_jump_factor * len(exp) / max(1.0, seg_frames))))
        start_win = max(1, min(3, n))
        end_win = max(1, min(3, n))
        start_hot = float(np.median(hot_smooth[:start_win])) if hot_smooth else -1
        end_hot = float(np.median(hot_smooth[-end_win:])) if hot_smooth else -1
        backward_big = [s for s in sm_steps if s <= -2]
        backward_small = [s for s in sm_steps if s == -1]
        forward_jumps = [s for s in raw_steps if s > jump_limit]
        allow_small = max(cfg.check_backward_allow_min, int(cfg.check_backward_allow_fraction * max(1, n)))
        start_ok = bool(start_hot >= 0 and start_hot <= 1.5)
        end_ok = bool(end_hot >= len(exp) - 2.5)
        direction_ok = bool(start_ok and end_ok and not backward_big and len(backward_small) <= allow_small)
        jump_ok = not forward_jumps
        hot = {"start_hot_index": _jnum(start_hot, 2), "end_hot_index": _jnum(end_hot, 2),
               "start_ok": start_ok, "end_ok": end_ok, "backward_big": len(backward_big),
               "backward_small": len(backward_small), "backward_small_allowed": allow_small,
               "forward_jumps": forward_jumps[:8], "jump_limit": jump_limit, "jump_ok": jump_ok,
               "direction_ok": direction_ok,
               "hot_trace_sampled": [hot_smooth[k] for k in range(0, n, max(1, n // 24))],
               "hot_trace_raw_sampled": [hot_idx[k] for k in range(0, n, max(1, n // 24))]}
        hot_out[axis_name] = hot
        grp["hot"] = hot
        if not direction_ok:
            hot_fail = True
            reasons.append({"code": "check_hot_direction", "detail": {"group": g, "axis": axis_name, **{k: hot[k] for k in
                             ("start_hot_index", "end_hot_index", "backward_big", "backward_small", "backward_small_allowed")}}})
            guidance.extend(["check_path_direction", "redo_check"])
            if not start_ok or not end_ok:
                guidance.append("check_path_corner")
        if not jump_ok:
            hot_fail = True
            reasons.append({"code": "check_hot_jump", "detail": {"group": g, "axis": axis_name,
                                                                 "forward_jumps": forward_jumps[:8], "jump_limit": jump_limit}})
            guidance.extend(["check_path_direction", "manual_review"])
        # continuity: support each frame + adjacent handoff | ZH: 连续性
        masks = active_masks[g]
        support = np.zeros(n, dtype=bool)
        any_mask = np.zeros(n, dtype=bool)
        for b in exp:
            if b in masks:
                any_mask |= masks[b]
        support = any_mask
        unsupported = [int(i) for i in np.where(~support)[0]]
        handoff_bad = []
        if len(det_boards) == len(exp):
            for i in range(len(exp) - 1):
                a_b, b_b = exp[i], exp[i + 1]
                if sup_on[b_b] > sup_off[a_b] + tie_tol_t:
                    handoff_bad.append([a_b, b_b])
        cont = {"unsupported_frames": len(unsupported), "unsupported_positions": unsupported[:12],
                "handoff_bad_pairs": handoff_bad}
        continuity_out[axis_name] = cont
        grp["continuity"] = cont
        if unsupported or handoff_bad:
            continuity_fail = True
            reasons.append({"code": "check_continuity", "detail": {"group": g, "axis": axis_name, **cont}})
            guidance.extend(["check_one_continuous_path", "redo_check"])
        groups_out[axis_name] = grp

    # corner: both end-of-segment-1 column and start-of-segment-2 row are hot together
    # ZH: 拐角（右上角）处“最后一列”和“第一行”应同时处于热点
    corner_ok = False
    corner_frames = []
    corner_detail = {}
    try:
        ma = active_masks[group_a]
        mb = active_masks[group_b]
        last_a = exp_a[-1]
        first_b = exp_b[0]
        overlap_frames = []
        if last_a in ma and first_b in mb:
            overlap_frames = [int(i) for i in np.where(ma[last_a] & mb[first_b])[0]]
        # hot corner: frame where hotA is at last (or second-last) and hotB at first (or second)
        hot_corner_frames = []
        for t in range(n):
            row_a = series[group_a][t]
            row_b = series[group_b][t]
            hot_a = max(exp_a, key=lambda b: float(row_a[b - 1]))
            hot_b = max(exp_b, key=lambda b: float(row_b[b - 1]))
            ia = exp_a.index(hot_a)
            ib = exp_b.index(hot_b)
            if ia >= len(exp_a) - 2 and ib <= 1:
                hot_corner_frames.append(t)
        corner_ok = bool(overlap_frames and hot_corner_frames)
        corner_frames = hot_corner_frames[:12]
        corner_detail = {"last_col_board": last_a, "first_row_board": first_b,
                         "interval_overlap_frames": len(overlap_frames),
                         "hot_corner_frames": len(hot_corner_frames),
                         "corner_frame_samples": corner_frames}
    except Exception as exc:  # pragma: no cover - defensive
        corner_detail = {"error": str(exc)}
    corner_out = {"ok": bool(corner_ok), **corner_detail}
    if not corner_ok:
        reasons.append({"code": "check_corner", "detail": corner_out})
        guidance.append("check_path_corner")
    continuity_out["corner"] = corner_out

    # final | ZH: 汇总
    failed_codes = {r["code"] for r in reasons}
    passed = not failed_codes
    if passed:
        guidance = []
    guide_list, guide_dedup = _check_failure([], guidance)
    return CheckResult(
        passed=bool(passed), independent=True, candidate_fingerprint=fp, run_id=run.run_id,
        reasons=tuple(reasons), guidance=tuple(guide_dedup), coverage=coverage_out,
        groups=groups_out, endpoints=endpoints_out, corner=corner_out,
        continuity=continuity_out, hot=hot_out, too_fast=too_fast,
        duration=duration, target_seconds=target, effective_rate=rate, contact_frames=n,
        local_gap_max=local_gap_max,
        evidence={
            "independent": True, "check_run_id": run.run_id, "training_run_ids": sorted(train_ids),
            "training_end_frame_no": candidate.training_end_frame_no, "check_start_frame_no": run.run_start_frame_no,
            "duration_s": _jnum(duration, 4), "target_seconds": target, "contact_frames": n,
            "effective_rate_hz": _jnum(rate, 4), "rows": rows, "cols": cols,
            "sensor_rows": s_rows, "sensor_cols": s_cols,
            "connected_rows": list(candidate.connected_rows), "connected_cols": list(candidate.connected_cols),
            "unused_rows": list(candidate.unused_rows), "unused_cols": list(candidate.unused_cols),
            "expected_sensor_cols_order": exp_a, "expected_sensor_rows_order": exp_b,
            "axis_swap": bool(axis_swap), "order_check": "offset_time", "auto_candidate_fp": fp,
            "path": "top-left -> top-right (along top edge) -> bottom-right (down right edge)",
        },
    )


# ---------------------------------------------------------------------------
# Captured run + incremental recognizer | ZH: 捕获的划动与增量识别器
# ---------------------------------------------------------------------------
@dataclass
class AxisRun:
    """ZH: 一次划动的降维时间序列（接触区间内逐帧每线强度，不含原始帧矩阵）。
    EN: Reduced time series of one swipe (per-line strength per frame inside the contact
    interval; raw frame matrices are not retained)."""

    axis: str
    kind: str
    reverse: bool
    run_id: int
    rows: int
    cols: int
    times: np.ndarray
    row_s: np.ndarray
    col_s: np.ndarray
    gaps_before: np.ndarray
    frame_nos: np.ndarray
    seqs: np.ndarray
    dt: float = 0.0
    duration: float = 0.0
    effective_rate: float = 0.0
    timebase: str = ""
    run_start_frame_no: int = 0
    run_end_frame_no: int = 0
    finish_reason: str = "released"
    overflow: bool = False
    overflow_dropped: int = 0
    bad_frames: int = 0
    duplicates: int = 0
    candidate_fingerprint: str = ""
    raw: dict = field(default_factory=dict)
    policy: Any = None


class SwipeRecognizer:
    """ZH: 逐帧增量识别器：有界队列 -> R16 解码/电导增量 -> 基线 -> 接触区间 -> 轴分析。
    可在引擎/采集线程调用 feed_frame（或直接注册 on_engine_data 回调），GUI 线程只读取
    事件与快照；不发送任何 STOP/START，不写记录。每个实例绑定一个板、连接代次、sid 与
    方向；其他设备被忽略，同板不同 sid/方向/代次会中止本轮并报告 binding 变化。
    EN: Incremental recognizer: bounded queue -> R16 decode / conductance delta -> baseline
    -> contact interval -> axis analysis.  feed_frame (or the on_engine_data callback) may
    be called from an engine/acquisition thread; the GUI thread only reads events and
    snapshots.  It sends no STOP/START and writes no records.  Each instance is bound to one
    board, connection generation, sid and direction; other devices are ignored while a
    different sid/direction/generation on the same board aborts the run as a binding change."""

    def __init__(self, rows: int, cols: int, *, board_key: str = "", generation: int = 0,
                 sid: int = 0, direction: int = DIR_FWD, source: str = "",
                 config: Optional[GestureConfig] = None, queue_capacity: Optional[int] = None,
                 auto_process: bool = True, strict_binding: bool = True,
                 monotonic_fn: Optional[Callable[[], float]] = None,
                 target_rows: Optional[int] = None, target_cols: Optional[int] = None,
                 connected_rows=None, connected_cols=None,
                 unused_confirmed: bool = False,
                 policy: Optional[ConnectionPolicy] = None):
        self.rows = int(rows)
        self.cols = int(cols)
        if self.rows <= 0 or self.cols <= 0:
            raise ValueError("rows/cols must be positive")
        self.cfg = config or DEFAULT_CONFIG
        self.board_key = str(board_key or "")
        self.generation = int(generation)
        self.sid = int(sid)
        self.direction = direction_code(direction)
        self.source = str(source or "")
        self.strict_binding = bool(strict_binding)
        # ZH: 大板接小阵列连接策略：默认整板；给定目标尺寸/连接集合时启用未接通道检测。
        # EN: Large-board/small-array policy: full board by default; target size and/or
        # connected sets enable unused-channel detection.
        self.policy = policy if policy is not None else build_connection_policy(
            self.rows, self.cols, target_rows=target_rows, target_cols=target_cols,
            connected_rows=connected_rows, connected_cols=connected_cols,
            unused_confirmed=unused_confirmed)
        self._mono = monotonic_fn or time.monotonic
        self.queue = FrameQueue(int(queue_capacity or self.cfg.queue_capacity))
        self._lock = threading.RLock()
        self._events: deque = deque()
        self._worker: Optional[threading.Thread] = None
        self._stop_worker_evt = threading.Event()
        self.auto_process = bool(auto_process)
        self.phase = "idle"
        self.aborted_reason: Optional[str] = None
        self.counters: dict = {
            "accepted": 0, "baseline_frames": 0, "idle_frames": 0, "foreign_device": 0,
            "foreign_session": 0, "rejected_shape": 0, "duplicates": 0, "stale": 0,
            "gaps": 0, "us_backwards": 0, "recv_backwards": 0, "dropped_overflow": 0,
            "queue_overflow_events": 0, "bad_frames": 0, "aborts": 0,
        }
        self._reset_session_state()

    # ---- internal state helpers | ZH: 内部状态辅助
    def _reset_session_state(self):
        self._last_seq: Optional[int] = None
        self._last_us_raw: Optional[int] = None
        self._us_unwrapped_us: int = 0
        self._first_recv: Optional[float] = None
        self._last_recv: Optional[float] = None
        self._recv_back_base: float = 0.0
        self._frame_counter = 0
        self._run_counter = 0
        self._rate_pts: deque = deque(maxlen=240)
        self._baseline_frames: list[GestureFrame] = []
        self._baseline_total = 0
        self._baseline_first_t = 0.0
        self._baseline_last_t = 0.0
        self._baseline_decimated = 0
        self._baseline_overflow_base = 0
        self._last_build_kept = -1
        self._baseline_model: Optional[BaselineModel] = None
        self._baseline_report: Optional[dict] = None
        self._last_ready_sig = None
        self._pending: Optional[dict] = None
        self._check_candidate: Optional[WiringCandidate] = None
        self._check_fingerprint: str = ""
        self.last_horizontal: Optional[AxisResult] = None
        self.last_vertical: Optional[AxisResult] = None
        self.last_horizontal_run: Optional[AxisRun] = None
        self.last_vertical_run: Optional[AxisRun] = None
        self.last_check: Optional[CheckResult] = None
        self.last_check_run: Optional[AxisRun] = None
        self._last_result: dict = {}
        self._last_wall_mono: float = 0.0

    def _emit(self, event: dict):
        self._events.append(event)

    # ---- lifecycle | ZH: 生命周期
    def start(self) -> dict:
        "ZH: 开始基线阶段（清空上一轮基线与运行，保留绑定与队列）。 EN: Start the baseline phase (clears previous baseline/runs; binding and queue stay)."
        with self._lock:
            self.phase = "baseline"
            self.aborted_reason = None
            self._baseline_frames = []
            self._baseline_total = 0
            self._baseline_first_t = 0.0
            self._baseline_last_t = 0.0
            self._baseline_decimated = 0
            self._baseline_overflow_base = self.counters["dropped_overflow"]
            self._last_build_kept = -1
            self._baseline_model = None
            self._baseline_report = None
            self._last_ready_sig = None
            self._pending = None
            self._check_candidate = None
            self._check_fingerprint = ""
            self.last_horizontal = None
            self.last_vertical = None
            self.last_horizontal_run = None
            self.last_vertical_run = None
            self.last_check = None
            self.last_check_run = None
            self._last_result = {}
            self._emit({"type": "started", "rows": self.rows, "cols": self.cols})
            return {"ok": True, "phase": self.phase}

    def stop(self, reason: str = "stopped") -> dict:
        "ZH: 仅停止本地识别（不向板卡发送任何命令）。 EN: Stop local recognition only (never sends any board command)."
        self.stop_worker()
        with self._lock:
            self.phase = "stopped"
            self._pending = None
            self._emit({"type": "stopped", "reason": str(reason)})
        return {"ok": True, "phase": self.phase}

    def reset(self):
        "ZH: 完全复位：清空队列、基线、运行、计数器与绑定后的状态（绑定字段保留）。 EN: Full local reset: clears queue, baseline, runs and counters (binding fields stay)."
        self.stop_worker()
        with self._lock:
            self.queue.clear()
            self._events.clear()
            for k in list(self.counters):
                self.counters[k] = 0
            self._reset_session_state()
            self.phase = "idle"
            self.aborted_reason = None

    def restart_baseline(self) -> dict:
        "ZH: 重新采集基线（保留绑定与已有事件）。 EN: Restart baseline capture (binding and queued events kept)."
        with self._lock:
            if self.phase in ("stopped", "aborted"):
                return {"ok": False, "error": "not_active"}
            self.phase = "baseline"
            self._pending = None
            self._baseline_frames = []
            self._baseline_total = 0
            self._baseline_first_t = 0.0
            self._baseline_last_t = 0.0
            self._baseline_decimated = 0
            self._baseline_overflow_base = self.counters["dropped_overflow"]
            self._last_build_kept = -1
            self._baseline_model = None
            self._baseline_report = None
            self._last_ready_sig = None
            self._emit({"type": "baseline_restarted"})
            return {"ok": True, "phase": self.phase}

    def abort(self, reason: str = "aborted") -> dict:
        "ZH: 中止本轮推断（由宿主在换板/断连/sid 或帧率变化时调用）；不发送命令。 EN: Abort this round (called by host on board/sid/rate change or disconnect); sends no command."
        with self._lock:
            if self.phase not in ("baseline", "ready", "awaiting_contact", "in_contact"):
                return {"ok": False, "error": "not_active"}
            self.phase = "aborted"
            self.aborted_reason = str(reason)
            self._pending = None
            self.counters["aborts"] += 1
            self._emit({"type": "aborted", "reason": self.aborted_reason})
            return {"ok": True, "reason": self.aborted_reason}

    # ---- worker thread | ZH: 后台消费线程（可选）
    def start_worker(self):
        "ZH: 启动后台消费线程（引擎回调只入队，适合高帧率；GUI 轮询事件/快照）。 EN: Start a background consumer (engine callback only enqueues; good for high rates; GUI polls events/snapshots)."
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._stop_worker_evt.clear()
            t = threading.Thread(target=self._worker_loop, name="gesture-recognizer", daemon=True)
            self._worker = t
            t.start()

    def stop_worker(self):
        "ZH: 停止后台消费线程并等待退出（超时 2 秒）。 EN: Stop the background consumer and wait up to 2 s."
        self._stop_worker_evt.set()
        t = self._worker
        self._worker = None
        if t is not None and t is not threading.current_thread():
            try:
                t.join(timeout=2.0)
            except Exception:
                pass

    def _worker_loop(self):
        while not self._stop_worker_evt.is_set():
            item = self.queue.pop()
            if item is None:
                time.sleep(0.002)
                continue
            try:
                self._process_frame(item)
            except Exception as exc:  # pragma: no cover - defensive
                self._emit({"type": "error", "code": "internal", "detail": str(exc)})

    # ---- feeding | ZH: 帧输入
    def on_engine_data(self, board, session, codes, frame, now_mono, wall):
        "ZH: Engine.add_data_listener 兼容签名；可直接注册为回调。仅入队，不阻塞引擎。 EN: Engine.add_data_listener-compatible signature; may be registered directly. Only enqueues, never blocks the engine."
        gf = gesture_frame_from_engine(board, session, codes, frame, now_mono, wall)
        if gf is None:
            with self._lock:
                self.counters["rejected_shape"] += 1
            return False
        return self.feed_frame(gf)

    def feed_frame(self, frame: GestureFrame, *, process: Optional[bool] = None) -> bool:
        "ZH: 输入一帧（线程安全）。默认立即增量处理；有后台线程时仅入队。 EN: Feed one frame (thread-safe). Processes incrementally by default; enqueues only when a background worker is active."
        if process is None:
            process = self.auto_process and self._worker is None
        ok = self.queue.push(frame)
        if not ok:
            with self._lock:
                self.counters["dropped_overflow"] += 1
                self.counters["queue_overflow_events"] += 1
            self._emit({"type": "overflow", "dropped": self.queue.dropped_overflow})
        if process and self._worker is None:
            self.process_pending()
        return ok

    def submit(self, frame: GestureFrame) -> bool:
        "ZH: 只入队，不处理（需要随后调用 process_pending 或 start_worker）。 EN: Enqueue only (call process_pending later or run a worker)."
        return self.feed_frame(frame, process=False)

    def process_pending(self) -> int:
        "ZH: 处理队列内所有帧；有后台线程时由线程负责。 EN: Process every queued frame; when a worker is running it owns consumption."
        if self._worker is not None and self._worker.is_alive():
            return 0
        n = 0
        while True:
            item = self.queue.pop()
            if item is None:
                break
            self._process_frame(item)
            n += 1
        return n

    # ---- clock helpers | ZH: 时钟辅助
    def _clock_update(self, frame: GestureFrame) -> dict:
        counters = self.counters
        raw_us = int(frame.device_us) & 0xFFFFFFFF
        if self._last_us_raw is None:
            self._us_unwrapped_us = 0
            self._last_us_raw = raw_us
            self._us_synced = True
        else:
            d = delta32(raw_us, self._last_us_raw)
            if d >= 0x80000000:
                counters["us_backwards"] += 1
                self._us_unwrapped_us += 0
            else:
                self._us_unwrapped_us += int(d)
            self._last_us_raw = raw_us
        t_dev = self._us_unwrapped_us / 1e6
        recv = float(frame.recv_mono)
        recv_valid = math.isfinite(recv) and recv > 0.0
        if recv_valid:
            if self._first_recv is None:
                self._first_recv = recv
                self._last_recv = recv
            elif self._last_recv is not None and recv < self._last_recv - 1e-9:
                counters["recv_backwards"] += 1
                recv = self._last_recv
            self._last_recv = recv
            t_recv = recv - (self._first_recv or 0.0)
        else:
            t_recv = t_dev
        return {"t_dev": float(t_dev), "t_recv": float(t_recv), "recv_valid": recv_valid}

    def rate_estimate(self) -> float:
        "ZH: 由最近有效完整帧估算实收整帧率（含丢帧影响；设备时钟优先）。 EN: Effective received full-frame rate from recent valid full frames (drops included; device clock preferred)."
        with self._lock:
            pts = list(self._rate_pts)
        if len(pts) < 2:
            return 0.0
        dev = np.array([p[0] for p in pts], dtype=np.float64)
        recv = np.array([p[1] for p in pts], dtype=np.float64)
        times, _src = _select_run_times(dev, recv)
        span = float(times[-1] - times[0]) if times.size else 0.0
        if span <= 0:
            return 0.0
        return (len(times) - 1) / span

    # ---- baseline | ZH: 基线
    def _rebuild_baseline(self) -> tuple[BaselineModel, dict]:
        # ZH: 已确认连接集合时基线只看这些行/列；连接集合未知时容忍整条不可用线并报告待确认。
        # EN: With confirmed connected sets the baseline only looks at those rows/cols; with
        # an unknown set, entirely unusable lines are tolerated and reported for confirmation.
        row_mask = self.policy.mask_rows() if self.policy.connected_rows is not None else None
        col_mask = self.policy.mask_cols() if self.policy.connected_cols is not None else None
        tolerate = self.policy.connected_rows is None
        model, report = build_baseline(self._baseline_frames, self.rows, self.cols, self.cfg,
                                       row_mask=row_mask, col_mask=col_mask,
                                       tolerate_unusable_lines=tolerate)
        report["policy"] = self.policy.to_dict()
        self._baseline_model = model
        self._baseline_report = report
        self._last_build_kept = len(self._baseline_frames)
        report["overflow_during_baseline"] = int(self.counters["dropped_overflow"] - self._baseline_overflow_base)
        report["decimated"] = int(self._baseline_decimated)
        report["baseline_frames_total"] = int(self._baseline_total)
        return model, report

    def baseline_status(self) -> dict:
        "ZH: 基线进度与质量快照（GUI 轮询用；不触发昂贵重算）。 EN: Baseline progress and quality snapshot (for GUI polling; does not trigger expensive rebuilds)."
        with self._lock:
            n = self._baseline_total
            dur = max(0.0, self._baseline_last_t - self._baseline_first_t)
            report = self._baseline_report
            ready = bool(n >= self.cfg.baseline_min_frames and dur >= self.cfg.baseline_min_seconds)
            ok = bool(ready and report is not None and report.get("ok", False))
            return {
                "phase": self.phase, "frames": int(n), "frames_used": len(self._baseline_frames),
                "duration_s": _jnum(dur, 3), "ready": ready, "ok": ok,
                "min_frames": self.cfg.baseline_min_frames, "min_seconds": self.cfg.baseline_min_seconds,
                "rate_hz": _jnum(self.rate_estimate(), 3), "report": report,
                "decimated": int(self._baseline_decimated),
                "overflow_during_baseline": int(self.counters["dropped_overflow"] - self._baseline_overflow_base),
            }

    def _maybe_build_baseline(self):
        n = self._baseline_total
        kept = len(self._baseline_frames)
        dur = max(0.0, self._baseline_last_t - self._baseline_first_t)
        if n < self.cfg.baseline_min_frames or dur < self.cfg.baseline_min_seconds:
            # still build a progress report once enough frames exist for noise estimate?
            if n < 6 or kept == self._last_build_kept:
                return
            step = 4
        else:
            step = 2 if kept < 40 else max(10, kept // 8)
        if self._last_build_kept >= 0 and (kept - self._last_build_kept) < step:
            return
        model, report = self._rebuild_baseline()
        sig = (bool(report.get("ready")), bool(report.get("ok")),
               tuple(r.get("code") for r in report.get("reasons", [])))
        if sig != self._last_ready_sig:
            self._last_ready_sig = sig
            if report.get("ready"):
                self._emit({"type": "baseline_ready" if report.get("ok") else "baseline_failed",
                            "report": _baseline_summary(report)})

    # ---- guidance | ZH: 指引
    def _sensor_dims_estimate(self) -> tuple:
        "ZH: 当前估计的传感器尺寸（用户坐标）：优先连接策略目标，其次训练结果，最后板端尺寸。 EN: Current sensor-dimension estimate (user frame): policy target first, then training results, then board size."
        if self.policy.target_rows is not None and self.policy.target_cols is not None:
            return int(self.policy.target_rows), int(self.policy.target_cols)
        h, v = self.last_horizontal, self.last_vertical
        if h is not None and v is not None and h.sensor_count and v.sensor_count:
            return int(v.sensor_count), int(h.sensor_count)
        if self.policy.connected_rows is not None and self.policy.connected_cols is not None:
            return len(self.policy.connected_rows), len(self.policy.connected_cols)
        return self.rows, self.cols

    def target_seconds(self, axis: str, *, rotate_observed: bool = False) -> Optional[int]:
        "ZH: 当前建议用时。训练轴按实际跨过的传感器线数（小阵列 9×9 用 9，而不是板端 12）；核对轴按传感器行+列。 EN: Suggested duration now: actual crossed sensor lines for training (9 for a 9x9 sensor on a 12x12 board, not the board's 12); sensor rows+cols for the check."
        rate = self.rate_estimate()
        if axis == AXIS_CHECK:
            rs, cs = self._sensor_dims_estimate()
            return recommended_check_seconds(rs, cs, rate, self.cfg)
        known_target = self.policy.target_for_run(axis)
        lines = known_target if known_target is not None else (self.cols if axis == AXIS_HORIZONTAL else self.rows)
        if rotate_observed:
            if known_target is None:
                lines = self.rows if axis == AXIS_HORIZONTAL else self.cols
            else:
                lines = known_target
        return recommended_swipe_seconds(lines, rate, self.cfg)

    def guidance_for(self, axis: str) -> dict:
        "ZH: 面向界面的指引：线数、实收帧率、建议秒数。 EN: UI guidance: line count, received rate, suggested seconds."
        rate = self.rate_estimate()
        if axis == AXIS_CHECK:
            rs, cs = self._sensor_dims_estimate()
            lines = rs + cs
        else:
            known_target = self.policy.target_for_run(axis)
            lines = known_target if known_target is not None else (self.cols if axis == AXIS_HORIZONTAL else self.rows)
        rs2, cs2 = self._sensor_dims_estimate()
        target = recommended_check_seconds(rs2, cs2, rate, self.cfg) if axis == AXIS_CHECK else recommended_swipe_seconds(lines, rate, self.cfg)
        return {"axis": axis, "lines": int(lines), "rate_hz": _jnum(rate, 3), "target_seconds": target,
                "frames_per_line": self.cfg.frames_per_line,
                "lines_from_target": bool(axis != AXIS_CHECK and self.policy.target_for_run(axis) is not None),
                "sensor_dims": [int(rs2), int(cs2)], "full_board": bool(self.policy.full_board)}

    def guidance_rate_hint(self, current_rate_hz: float, recommended_rate_hz: Optional[float],
                           lines: int) -> dict:
        "ZH: 依据当前实收帧率给速度建议；可选宿主支持的更高推荐帧率只做提示，不自行换速。 EN: Pace advice from received rate; an optional host-supported faster rate is only a hint and never switches rate by itself."
        cur_t = recommended_swipe_seconds(lines, current_rate_hz, self.cfg)
        rec_t = recommended_swipe_seconds(lines, recommended_rate_hz, self.cfg) if recommended_rate_hz else None
        slower = bool(rec_t is not None and cur_t is not None and rec_t < cur_t)
        return {"lines": int(lines), "current_rate_hz": _jnum(current_rate_hz, 3),
                "current_target_seconds": cur_t, "recommended_rate_hz": _jnum(recommended_rate_hz, 3),
                "recommended_target_seconds": rec_t, "faster_rate_available": slower}

    # ---- swipe control | ZH: 划动控制
    def begin_swipe(self, axis: str, *, reverse: bool = False) -> dict:
        "ZH: 进入等待接触状态（横/竖训练划动）。基线未就绪或不合格时拒绝开始。 EN: Arm a training swipe (horizontal/vertical). Refused when baseline is not ready or not qualified."
        if axis not in (AXIS_HORIZONTAL, AXIS_VERTICAL):
            return {"ok": False, "error": "bad_axis"}
        with self._lock:
            if self.phase not in ("ready", "baseline"):
                return {"ok": False, "error": "bad_phase", "phase": self.phase}
            if self._baseline_model is None or self._baseline_report is None or not self._baseline_report.get("ok"):
                # final forced rebuild from all baseline frames | ZH: 用全部基线帧做最终重建
                if len(self._baseline_frames) >= self.cfg.baseline_min_frames:
                    self._rebuild_baseline()
                if self._baseline_report is None or not self._baseline_report.get("ok"):
                    rep = self._baseline_report or {}
                    return {"ok": False, "error": "baseline_not_ok", "report": _baseline_summary(rep)}
            if self._baseline_model is None:
                return {"ok": False, "error": "baseline_not_ok"}
            self._arm_run(axis=axis, kind=KIND_TRAINING, reverse=bool(reverse), candidate=None)
            return {"ok": True, "phase": self.phase, "target_seconds": self.target_seconds(axis)}

    def begin_check(self, candidate: WiringCandidate, *, reverse: bool = False) -> dict:
        "ZH: 进入等待接触状态（独立 L 形核对）。核对是全新一次划动，不能复用训练数据。 EN: Arm the independent L-path check. The check is a brand-new swipe and never reuses training data."
        if candidate is None or not isinstance(candidate, WiringCandidate):
            return {"ok": False, "error": "no_candidate"}
        with self._lock:
            if self.phase not in ("ready",):
                return {"ok": False, "error": "bad_phase", "phase": self.phase}
            if self._baseline_model is None or self._baseline_report is None or not self._baseline_report.get("ok"):
                return {"ok": False, "error": "baseline_not_ok"}
            if not candidate.mapping_complete or candidate.has_conflict or candidate.axis_state not in ("normal", "swapped"):
                return {"ok": False, "error": "candidate_incomplete"}
            self._check_candidate = candidate
            self._check_fingerprint = candidate.fingerprint()
            self._arm_run(axis=AXIS_CHECK, kind=KIND_CHECK, reverse=bool(reverse), candidate=candidate)
            return {"ok": True, "phase": self.phase, "target_seconds": self.target_seconds(AXIS_CHECK)}

    def _arm_run(self, *, axis: str, kind: str, reverse: bool, candidate: Optional[WiringCandidate]):
        self._run_counter += 1
        self._pending = {
            "axis": axis, "kind": kind, "reverse": bool(reverse), "run_id": self._run_counter,
            "rows": self.rows, "cols": self.cols,
            "row_s": [], "col_s": [], "t_dev": [], "t_recv": [], "seqs": [], "gaps": [], "frame_nos": [],
            "bad_frames": 0,
            "contact": False, "contact_start": None, "last_active": None, "inactive": 0,
            "started_mono": float(self._mono()), "first_t_dev": None, "first_t_recv": None,
            "start_frame_no": self._frame_counter,
            "overflow_base": int(self.counters["dropped_overflow"]),
            "dup_base": int(self.counters["duplicates"]),
            "bad_base": int(self.counters["bad_frames"]),
            "candidate": candidate,
            "candidate_fingerprint": candidate.fingerprint() if candidate is not None else "",
            "release_frames": self._release_frames(),
            "policy": self.policy,
        }
        self.phase = "awaiting_contact"

    def _release_frames(self) -> int:
        rate = self.rate_estimate()
        n = int(math.ceil(self.cfg.release_confirm_seconds * rate)) if rate > 0 else self.cfg.release_min_frames
        return max(self.cfg.release_min_frames, min(self.cfg.release_max_frames, n))

    def cancel_swipe(self) -> dict:
        "ZH: 取消当前等待/进行中的划动，回到基线就绪状态。 EN: Cancel the armed/ongoing swipe and return to baseline-ready state."
        with self._lock:
            if self._pending is None:
                return {"ok": False, "error": "no_active_run"}
            self._pending = None
            self.phase = "ready"
            self._emit({"type": "swipe_cancelled"})
            return {"ok": True}

    def end_swipe(self) -> dict:
        "ZH: 立即结束当前划动（不等待抬手确认；供测试/超时使用）。 EN: Finish the current swipe immediately (without waiting for release confirmation; for tests/timeouts)."
        with self._lock:
            if self._pending is None:
                return {"ok": False, "error": "no_active_run"}
            p = self._pending
            if not p["contact"] or p["last_active"] is None:
                self._pending = None
                self.phase = "ready"
                self._emit({"type": "run_error", "code": "no_contact", "axis": p["axis"]})
                return {"ok": False, "error": "no_contact"}
            self._finish_run(p, end_idx=int(p["last_active"]), reason="ended")
            return {"ok": True}

    def tick(self, now_mono: Optional[float] = None) -> Optional[dict]:
        "ZH: 超时检查（仅真实采集/联调时调用；合成时间测试不要用真实时钟调用）。等待接触超时则取消；接触中长时间无帧则中止。 EN: Timeout check (call only for live capture; synthetic-time tests should not call with the real clock). Cancels when waiting for contact times out; aborts when frames stop mid-contact."
        now = float(self._mono() if now_mono is None else now_mono)
        with self._lock:
            p = self._pending
            if p is None:
                return None
            if self.phase == "awaiting_contact":
                if now - p["started_mono"] > self.cfg.await_timeout_seconds:
                    axis = p["axis"]
                    self._pending = None
                    self.phase = "ready"
                    ev = {"type": "no_contact", "axis": axis, "timeout_s": self.cfg.await_timeout_seconds}
                    self._emit(ev)
                    return ev
            elif self.phase == "in_contact":
                stale = now - self._last_wall_mono
                rate = self.rate_estimate()
                limit = max(2.0, 4.0 / rate) if rate > 0 else 3.0
                if stale > limit:
                    return self.abort("stale_frames")
            return None

    # ---- frame processing | ZH: 逐帧处理
    def _process_frame(self, frame: GestureFrame):
        with self._lock:
            if self.phase in ("idle", "stopped", "aborted"):
                return
            if not isinstance(frame, GestureFrame):
                self.counters["rejected_shape"] += 1
                return
            # binding filters | ZH: 绑定过滤
            if self.board_key or frame.board_key:
                if frame.board_key != self.board_key:
                    self.counters["foreign_device"] += 1
                    return
            if frame.generation != self.generation or frame.sid != self.sid or frame.direction != self.direction:
                self.counters["foreign_session"] += 1
                if self.strict_binding and self.phase in ("baseline", "ready", "awaiting_contact", "in_contact"):
                    self.abort("binding_changed")
                return
            if frame.rows != self.rows or frame.cols != self.cols or not frame.shape_ok():
                self.counters["rejected_shape"] += 1
                if self.phase in ("awaiting_contact", "in_contact") and self._pending is not None:
                    self._pending["bad_frames"] += 1
                    self.counters["bad_frames"] += 1
                return
            # sequence accounting | ZH: 序号
            gap_before = 0
            if self._last_seq is not None:
                d = delta32(frame.seq, self._last_seq)
                if d == 0:
                    self.counters["duplicates"] += 1
                    return
                if d >= 0x80000000:
                    self.counters["stale"] += 1
                    return
                if d > 1:
                    gap_before = int(d - 1)
                    self.counters["gaps"] += gap_before
            self._last_seq = int(frame.seq)
            clock = self._clock_update(frame)
            t_dev = clock["t_dev"]
            t_recv = clock["t_recv"]
            self._rate_pts.append((t_dev, t_recv))
            self._frame_counter += 1
            frame_no = self._frame_counter
            self._last_wall_mono = float(self._mono())
            self.counters["accepted"] += 1

            if self.phase == "baseline":
                self._baseline_total += 1
                self.counters["baseline_frames"] += 1
                if self._baseline_total == 1:
                    self._baseline_first_t = t_dev
                self._baseline_last_t = t_dev
                self._baseline_frames.append(frame)
                if len(self._baseline_frames) > self.cfg.baseline_max_frames:
                    kept = self._baseline_frames[::2]
                    if kept[-1] is not self._baseline_frames[-1]:
                        kept.append(self._baseline_frames[-1])
                    self._baseline_frames = kept
                    self._baseline_decimated += 1
                    self._last_build_kept = -1
                self._maybe_build_baseline()
                return
            if self.phase == "ready":
                self.counters["idle_frames"] += 1
                return
            p = self._pending
            if p is None:
                return
            if p["first_t_dev"] is None:
                p["first_t_dev"] = t_dev
                p["first_t_recv"] = t_recv
            # aggregate incrementally | ZH: 逐帧增量聚合
            agg = _aggregate_frame(self._baseline_model, frame.codes, self.rows, self.cols, self.cfg)
            p["row_s"].append(agg["row_s"])
            p["col_s"].append(agg["col_s"])
            p["t_dev"].append(t_dev)
            p["t_recv"].append(t_recv)
            p["seqs"].append(int(frame.seq))
            p["gaps"].append(int(gap_before))
            p["frame_nos"].append(int(frame_no))
            idx = len(p["row_s"]) - 1
            activity = self._frame_activity(agg["row_s"], agg["col_s"])
            if not p["contact"]:
                if activity >= self.cfg.onset_activity:
                    p["contact"] = True
                    p["contact_start"] = idx
                    p["last_active"] = idx
                    p["inactive"] = 0
                    self.phase = "in_contact"
                    self._emit({"type": "contact_started", "axis": p["axis"], "kind": p["kind"],
                                "run_id": p["run_id"]})
                else:
                    # waiting for contact | ZH: 等待接触
                    if len(p["row_s"]) > self.cfg.max_run_frames or (
                            t_dev - (p["first_t_dev"] or 0.0)) > self.cfg.await_timeout_seconds:
                        axis = p["axis"]
                        self._pending = None
                        self.phase = "ready"
                        self._emit({"type": "no_contact", "axis": axis,
                                    "timeout_s": self.cfg.await_timeout_seconds})
                return
            # in contact | ZH: 接触中
            if activity > self.cfg.release_activity:
                p["last_active"] = idx
                p["inactive"] = 0
            else:
                p["inactive"] += 1
                if p["inactive"] < p["release_frames"]:
                    p["last_active"] = idx if p["last_active"] is None else p["last_active"]
            elapsed = t_dev - (p["first_t_dev"] or 0.0)
            too_long = len(p["row_s"]) >= self.cfg.max_run_frames or elapsed >= self.cfg.max_run_seconds
            if p["inactive"] >= p["release_frames"]:
                self._finish_run(p, end_idx=int(p["last_active"] if p["last_active"] is not None else idx),
                                 reason="released")
            elif too_long:
                end_i = int(p["last_active"] if p["last_active"] is not None else idx)
                reason = "too_many_frames" if len(p["row_s"]) >= self.cfg.max_run_frames else "too_long"
                self._finish_run(p, end_idx=end_i, reason=reason)

    def _frame_activity(self, row_s: np.ndarray, col_s: np.ndarray) -> float:
        vals = []
        for s, gate in ((row_s, self._baseline_model.row_gate), (col_s, self._baseline_model.col_gate)):
            mask = np.isfinite(gate) & (gate > 0)
            if np.any(mask):
                vals.append(float(np.max(s[mask] / gate[mask])))
        return max(vals) if vals else 0.0

    def _finish_run(self, p: dict, *, end_idx: int, reason: str):
        start_idx = int(p["contact_start"] if p["contact_start"] is not None else 0)
        end_idx = max(start_idx, min(int(end_idx), len(p["row_s"]) - 1))
        row_s = np.asarray(p["row_s"][start_idx:end_idx + 1], dtype=np.float64)
        col_s = np.asarray(p["col_s"][start_idx:end_idx + 1], dtype=np.float64)
        t_dev = np.asarray(p["t_dev"][start_idx:end_idx + 1], dtype=np.float64)
        t_recv = np.asarray(p["t_recv"][start_idx:end_idx + 1], dtype=np.float64)
        seqs = np.asarray(p["seqs"][start_idx:end_idx + 1], dtype=np.int64)
        frame_nos = np.asarray(p["frame_nos"][start_idx:end_idx + 1], dtype=np.int64)
        gaps = np.asarray(p["gaps"][start_idx:end_idx + 1], dtype=np.int64)
        if gaps.size:
            gaps[0] = 0
        times, timebase = _select_run_times(t_dev, t_recv)
        n = int(times.size)
        if n > 0:
            times = times - times[0]
            diffs = np.diff(times)
            pos = diffs[diffs > 0]
            dt = float(np.median(pos)) if pos.size else 0.0
            if dt <= 0 and self._baseline_model is not None:
                dt = max(0.0, self._baseline_model.frame_dt)
            duration = float(times[-1] + dt) if dt > 0 else float(times[-1] - times[0])
            rate = n / duration if duration > 0 else 0.0
        else:
            dt = 0.0
            duration = 0.0
            rate = 0.0
        overflow_dropped = int(self.counters["dropped_overflow"] - p["overflow_base"])
        run = AxisRun(
            axis=p["axis"], kind=p["kind"], reverse=bool(p["reverse"]), run_id=int(p["run_id"]),
            rows=self.rows, cols=self.cols, times=times, row_s=row_s, col_s=col_s,
            gaps_before=gaps, frame_nos=frame_nos, seqs=seqs, dt=dt, duration=duration,
            effective_rate=rate, timebase=timebase,
            run_start_frame_no=int(frame_nos[0]) if n else self._frame_counter,
            run_end_frame_no=int(frame_nos[-1]) if n else self._frame_counter,
            finish_reason=str(reason), overflow=bool(overflow_dropped > 0), overflow_dropped=overflow_dropped,
            bad_frames=int(p["bad_frames"]), duplicates=int(self.counters["duplicates"] - p["dup_base"]),
            candidate_fingerprint=str(p["candidate_fingerprint"]),
            policy=p.get("policy", self.policy),
            raw={"release_frames": p["release_frames"], "start_idx": start_idx, "end_idx": end_idx,
                 "trimmed_frames": int(start_idx + (len(p["row_s"]) - 1 - end_idx))},
        )
        self._pending = None
        self.phase = "ready"
        event = {"type": "swipe_complete", "axis": run.axis, "kind": run.kind, "run": run}
        if run.kind == KIND_CHECK:
            candidate = p.get("candidate")
            if candidate is None:
                event["type"] = "run_error"
                event["code"] = "no_candidate"
                self._emit(event)
                return
            result = verify_l_path(run, candidate, self._baseline_model, self.cfg)
            self.last_check = result
            self.last_check_run = run
            self._last_result["check"] = result
            event["type"] = "check_complete"
            event["result"] = result
            self._emit(event)
        else:
            result = analyze_axis(run, run.axis, self._baseline_model, self.cfg)
            if run.axis == AXIS_HORIZONTAL:
                self.last_horizontal = result
                self.last_horizontal_run = run
            else:
                self.last_vertical = result
                self.last_vertical_run = run
            self._last_result[run.axis] = result
            event["result"] = result
            self._emit(event)

    # ---- live status | ZH: 实时状态（覆盖、节奏、过快提示、丢帧）
    def live_status(self) -> dict:
        "ZH: 当前划动的实时进度：有效覆盖、建议用时、是否过快、局部丢帧与轴观测提示。 EN: Live progress of the current swipe: effective coverage, suggested pace, too-fast flag, local drops and observed-axis hint."
        with self._lock:
            p = self._pending
            rate = self.rate_estimate()
            out = {"phase": self.phase, "contact": False, "rate_hz": _jnum(rate, 3),
                   "expected_group": None, "observed_group": None, "primary_group": None,
                   "primary_detected": 0, "primary_total": 0, "coverage": {}, "target_seconds": None,
                   "elapsed_s": 0.0, "frames": 0, "too_fast": False, "dropped_frames": 0,
                   "local_gap_max": 0, "local_gap": False, "groups": {}}
            if p is None:
                return out
            axis = p["axis"]
            policy = p.get("policy", self.policy)
            check_total = None
            target_known_lines = None
            if axis == AXIS_CHECK:
                expected_group = None
                rs_e, cs_e = self._sensor_dims_estimate()
                check_total = int(rs_e + cs_e)
                target = recommended_check_seconds(rs_e, cs_e, rate, self.cfg)
                out["target_seconds"] = target
                out["sensor_dims"] = [int(rs_e), int(cs_e)]
            else:
                expected_group = GROUP_COL if axis == AXIS_HORIZONTAL else GROUP_ROW
                out["expected_group"] = expected_group
                target_known_lines = policy.target_for_run(axis)
                lines_live = target_known_lines if target_known_lines is not None else (self.cols if axis == AXIS_HORIZONTAL else self.rows)
                target = recommended_swipe_seconds(lines_live, rate, self.cfg)
                out["target_seconds"] = target
                out["target_lines"] = target_known_lines
            n = len(p["row_s"])
            out["frames"] = n
            if not p["contact"]:
                return out
            out["contact"] = True
            row_arr = np.asarray(p["row_s"], dtype=np.float64)
            col_arr = np.asarray(p["col_s"], dtype=np.float64)
            start = int(p["contact_start"] or 0)
            row_c = row_arr[start:]
            col_c = col_arr[start:]
            det_counts = {}
            det_groups = {}
            peaks = {}
            for g, arr in ((GROUP_ROW, row_c), (GROUP_COL, col_c)):
                gates = self._baseline_model.row_gate if g == GROUP_ROW else self._baseline_model.col_gate
                if arr.size == 0:
                    det_counts[g] = 0
                    peaks[g] = 0.0
                    det_groups[g] = []
                    continue
                mx = arr.max(axis=0)
                peak = float(mx.max())
                peaks[g] = peak
                finite_gate = np.where(np.isfinite(gates), gates, np.inf)
                det = (mx > np.maximum(1.5 * finite_gate, 0.10 * peak)) & (mx > 0.0)
                det_counts[g] = int(det.sum())
                det_groups[g] = [int(i) + 1 for i in np.where(det)[0]]
            out["groups"] = {GROUP_ROW: {"detected": det_counts[GROUP_ROW], "total": self.rows},
                             GROUP_COL: {"detected": det_counts[GROUP_COL], "total": self.cols}}
            t_dev = np.asarray(p["t_dev"][start:], dtype=np.float64)
            t_recv = np.asarray(p["t_recv"][start:], dtype=np.float64)
            times, _src = _select_run_times(t_dev, t_recv)
            dt = self._baseline_model.frame_dt if self._baseline_model is not None else 0.0
            elapsed = float(times[-1] - times[0] + dt) if times.size else 0.0
            out["elapsed_s"] = _jnum(elapsed, 3)
            if axis == AXIS_CHECK:
                total = int(check_total if check_total is not None else (self.rows + self.cols))
                detected = det_counts[GROUP_ROW] + det_counts[GROUP_COL]
                out["primary_group"] = "both"
                out["primary_detected"] = int(detected)
                out["primary_total"] = int(total)
                cov = detected / total if total else 0.0
                out["coverage"] = {"combined": {"detected": int(detected), "total": int(total)}}
                primary = "both"
            else:
                # Prefer the expected group; if it is silent while the other group is clearly
                # sweeping, treat the other group as observed (axis-swap / wrong-axis hint).
                primary = expected_group
                other = GROUP_ROW if expected_group == GROUP_COL else GROUP_COL
                if det_counts[expected_group] <= 1 and det_counts[other] >= max(2, det_counts[expected_group] + 2):
                    primary = other
                    out["observed_group"] = other
                out["primary_group"] = primary
                out["primary_detected"] = int(det_counts[primary])
                # ZH: 实际跨过线数：目标/已知集合优先；目标未知时用当前已响应线数估算并实时更新建议用时。
                # EN: Actually crossed lines: target/known set first; with an unknown target use
                # the currently detected line count and update the pace target live.
                if target_known_lines is not None:
                    primary_total = int(target_known_lines)
                elif det_counts[primary] >= 2:
                    primary_total = int(det_counts[primary])
                    target = recommended_swipe_seconds(primary_total, rate, self.cfg)
                    out["target_seconds"] = target
                else:
                    primary_total = int(self.rows if primary == GROUP_ROW else self.cols)
                out["primary_total"] = primary_total
                out["coverage"] = {primary: {"detected": int(det_counts[primary]), "total": int(out["primary_total"])}}
                cov = det_counts[primary] / max(1, out["primary_total"])
            detected_n = max(1, out["primary_detected"])
            out["frames"] = int(n - start)
            if target:
                if (cov > 0.70 and elapsed < 0.55 * target) or (
                        out["frames"] < 1.5 * detected_n and cov > 0.45 and elapsed < 0.8 * target):
                    out["too_fast"] = True
            gaps = np.asarray(p["gaps"][start:], dtype=np.int64)
            missing = np.maximum(gaps[1:] - 1, 0) if gaps.size > 1 else np.zeros(0, dtype=np.int64)
            out["dropped_frames"] = int(missing.sum()) if missing.size else 0
            out["local_gap_max"] = int(missing.max()) if missing.size else 0
            out["local_gap"] = bool(out["local_gap_max"] >= 2)
            return out

    # ---- events / stats | ZH: 事件与统计
    def drain_events(self) -> list:
        with self._lock:
            ev = list(self._events)
            self._events.clear()
            return ev

    def to_snapshot(self) -> dict:
        "ZH: 供界面/证据读取的紧凑快照。 EN: Compact snapshot for UI/evidence."
        with self._lock:
            return {"phase": self.phase, "aborted_reason": self.aborted_reason,
                    "binding": {"board_key": self.board_key, "generation": self.generation,
                                "sid": self.sid, "direction": direction_name(self.direction),
                                "source": self.source, "rows": self.rows, "cols": self.cols},
                    "counters": dict(self.counters), "queue": self.queue.snapshot(),
                    "baseline": self.baseline_status(), "live": self.live_status(),
                    "has_horizontal": self.last_horizontal is not None,
                    "has_vertical": self.last_vertical is not None,
                    "has_check": self.last_check is not None,
                    "worker": bool(self._worker is not None and self._worker.is_alive())}


# ---------------------------------------------------------------------------
# Deterministic gesture simulator | ZH: 确定性手势模拟器（算法侧不可见真值）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GestureTruth:
    """ZH: 隐藏真值：板端 (row,col) -> 用户约定方向的传感器 (sensor_row,sensor_col)，
    语义与 WiringCandidate 完全一致（一基；轴互换时 row_to_sensor 值是传感器列号，
    col_to_sensor 值是传感器行号）。支持大板接小阵列：未接板端通道用 None 表示，
    此时传感器尺寸由非 None 连接数派生。真值只用于生成数据与评估，绝不传入识别器。
    EN: Hidden truth: board (row,col) -> user-frame sensor (sensor_row,sensor_col) with
    the same semantics as WiringCandidate (1-based; under axis swap, row_to_sensor values
    are sensor columns and col_to_sensor values are sensor rows).  Supports a small sensor
    on a larger board: unconnected board channels are None and sensor dimensions are
    derived from the connected counts.  Truth is used only for generation/evaluation,
    never passed to the recognizer."""

    rows: int
    cols: int
    row_to_sensor: tuple
    col_to_sensor: tuple
    axis_swap: bool = False

    def __post_init__(self):
        object.__setattr__(self, "rows", int(self.rows))
        object.__setattr__(self, "cols", int(self.cols))
        object.__setattr__(self, "row_to_sensor", tuple(None if v is None else int(v) for v in self.row_to_sensor))
        object.__setattr__(self, "col_to_sensor", tuple(None if v is None else int(v) for v in self.col_to_sensor))
        object.__setattr__(self, "axis_swap", bool(self.axis_swap))
        self.validate()

    @property
    def connected_rows(self) -> tuple:
        return tuple(i + 1 for i, v in enumerate(self.row_to_sensor) if v is not None)

    @property
    def connected_cols(self) -> tuple:
        return tuple(j + 1 for j, v in enumerate(self.col_to_sensor) if v is not None)

    @property
    def unused_rows(self) -> tuple:
        return tuple(i + 1 for i, v in enumerate(self.row_to_sensor) if v is None)

    @property
    def unused_cols(self) -> tuple:
        return tuple(j + 1 for j, v in enumerate(self.col_to_sensor) if v is None)

    @property
    def sensor_rows(self) -> int:
        return len(self.connected_cols) if self.axis_swap else len(self.connected_rows)

    @property
    def sensor_cols(self) -> int:
        return len(self.connected_rows) if self.axis_swap else len(self.connected_cols)

    def validate(self):
        if self.rows <= 0 or self.cols <= 0:
            raise ValueError("invalid dimensions")
        if len(self.row_to_sensor) != self.rows or len(self.col_to_sensor) != self.cols:
            raise ValueError("mapping arrays must have board length")
        rv = [v for v in self.row_to_sensor if v is not None]
        cv = [v for v in self.col_to_sensor if v is not None]
        if sorted(rv) != list(range(1, len(rv) + 1)) or sorted(cv) != list(range(1, len(cv) + 1)):
            raise ValueError("connected values must be permutations of 1..connected_count")
        if not rv or not cv:
            raise ValueError("at least one connected row and column are required")
        if self.axis_swap:
            if len(cv) != len(rv):
                # ZH: 轴互换时板端行数=传感器列数、板端列数=传感器行数，二者独立，可不等。
                pass
        # sensor dims are derived; both orientations are valid as long as connected sets are non-empty

    @classmethod
    def identity(cls, rows: int, cols: int, axis_swap: bool = False) -> "GestureTruth":
        return cls(rows=rows, cols=cols, row_to_sensor=tuple(range(1, rows + 1)),
                   col_to_sensor=tuple(range(1, cols + 1)), axis_swap=axis_swap)

    @classmethod
    def from_permutations(cls, rows: int, cols: int, row_perm=None, col_perm=None,
                          axis_swap: bool = False) -> "GestureTruth":
        "ZH: 用排列构造真值（缺省恒等）。 EN: Build truth from permutations (identity when omitted)."
        rp = tuple(range(1, rows + 1)) if row_perm is None else tuple(int(v) for v in row_perm)
        cp = tuple(range(1, cols + 1)) if col_perm is None else tuple(int(v) for v in col_perm)
        return cls(rows=rows, cols=cols, row_to_sensor=rp, col_to_sensor=cp, axis_swap=axis_swap)

    def mapping(self) -> dict:
        return {"board_rows": self.rows, "board_cols": self.cols,
                "sensor_rows": self.sensor_rows, "sensor_cols": self.sensor_cols,
                "axis_swap": self.axis_swap, "row_to_sensor": list(self.row_to_sensor),
                "col_to_sensor": list(self.col_to_sensor),
                "connected_rows": list(self.connected_rows), "connected_cols": list(self.connected_cols),
                "unused_rows": list(self.unused_rows), "unused_cols": list(self.unused_cols)}

    def matches(self, candidate: Optional[WiringCandidate]) -> bool:
        "ZH: 候选是否与真值完全一致（含尺寸、轴、未接通道）。 EN: Whether a candidate equals the truth exactly (dimensions, axis and unused channels included)."
        if candidate is None or not candidate.mapping_complete:
            return False
        return bool(candidate.axis_swap == self.axis_swap and
                    candidate.board_rows == self.rows and candidate.board_cols == self.cols and
                    candidate.sensor_rows == self.sensor_rows and candidate.sensor_cols == self.sensor_cols and
                    tuple(candidate.row_to_sensor) == self.row_to_sensor and
                    tuple(candidate.col_to_sensor) == self.col_to_sensor and
                    tuple(candidate.unused_rows) == self.unused_rows and
                    tuple(candidate.unused_cols) == self.unused_cols)

    def apply_to_matrix(self, data) -> np.ndarray:
        "ZH: 真值应用（仅证据/测试使用）。 EN: Apply truth (evidence/tests only)."
        arr = np.asarray(data)
        out = np.empty((self.sensor_rows, self.sensor_cols), dtype=arr.dtype)
        cr = [i for i, v in enumerate(self.row_to_sensor) if v is not None]
        cc = [j for j, v in enumerate(self.col_to_sensor) if v is not None]
        sub = arr[np.ix_(cr, cc)]
        if not self.axis_swap:
            rt = [self.row_to_sensor[i] - 1 for i in cr]
            ct = [self.col_to_sensor[j] - 1 for j in cc]
            out[np.ix_(rt, ct)] = sub
        else:
            rt = [self.col_to_sensor[j] - 1 for j in cc]
            ct = [self.row_to_sensor[i] - 1 for i in cr]
            out[np.ix_(rt, ct)] = sub.T
        return out


def user_truth_for_pose(rows: int, cols: int, native_row_to_sensor, native_col_to_sensor, *,
                        native_axis_swap: bool = False, rotation: int = 0) -> GestureTruth:
    """ZH: 将“原始接线（相对传感器原生左上角）+ 设备/屏幕旋转”换算为用户约定左上角
    坐标系下的真值。旋转 90/270 会交换用户视线的行列轴（轴互换候选）；180 使两轴反向；
    若原生接线本身已行列互换，则与 90/270 复合后可能抵消。此函数只用于生成真值。
    EN: Convert native wiring (relative to the sensor's native top-left) plus device/screen
    rotation into user-frame truth.  Rotation 90/270 swaps the user-view axes (axis-swap
    candidate); 180 reverses both axes; a native axis swap composed with 90/270 may cancel.
    Used for truth generation only."""
    rot = int(rotation) % 360
    if rot not in (0, 90, 180, 270):
        raise ValueError("rotation must be 0/90/180/270")
    native_row = [int(v) for v in native_row_to_sensor]
    native_col = [int(v) for v in native_col_to_sensor]
    if sorted(native_row) != list(range(1, rows + 1)) or sorted(native_col) != list(range(1, cols + 1)):
        raise ValueError("native mapping must be a permutation")
    n_rows = cols if native_axis_swap else rows   # native sensor rows
    n_cols = rows if native_axis_swap else cols   # native sensor cols

    def rotate(axis: str, value: int) -> tuple[str, int]:
        "ZH: 原生 (axis, value) -> 用户 (axis, value)。 EN: native (axis, value) -> user (axis, value)."
        if axis == "row":
            if rot == 0:
                return "row", value
            if rot == 90:
                return "col", n_rows + 1 - value
            if rot == 180:
                return "row", n_rows + 1 - value
            return "col", value
        if rot == 0:
            return "col", value
        if rot == 90:
            return "row", value
        if rot == 180:
            return "col", n_cols + 1 - value
        return "row", n_cols + 1 - value

    u_rows = n_rows if rot in (0, 180) else n_cols
    u_cols = n_cols if rot in (0, 180) else n_rows
    # board row channels | ZH: 板端行通道
    if native_axis_swap:
        row_coords = [rotate("col", native_row[i]) for i in range(rows)]  # board row -> native col value = native_row[i]
    else:
        row_coords = [rotate("row", native_row[i]) for i in range(rows)]
    col_coords = [rotate("row", native_col[j]) for j in range(cols)] if native_axis_swap else [rotate("col", native_col[j]) for j in range(cols)]
    row_axes = {a for a, _ in row_coords}
    col_axes = {a for a, _ in col_coords}
    if row_axes == {"row"} and col_axes == {"col"}:
        # user rows come from board rows; user cols from board cols -> normal user axis
        r_map = tuple(v for _, v in row_coords)
        c_map = tuple(v for _, v in col_coords)
        truth = GestureTruth(rows=rows, cols=cols, row_to_sensor=r_map, col_to_sensor=c_map, axis_swap=False)
        if truth.sensor_rows != u_rows or truth.sensor_cols != u_cols:
            raise ValueError("pose rotation geometry inconsistent (normal)")
        return truth
    if row_axes == {"col"} and col_axes == {"row"}:
        # board rows map to user cols, board cols map to user rows -> swapped user axis
        r_map = tuple(v for _, v in row_coords)
        c_map = tuple(v for _, v in col_coords)
        truth = GestureTruth(rows=rows, cols=cols, row_to_sensor=r_map, col_to_sensor=c_map, axis_swap=True)
        if truth.sensor_rows != u_rows or truth.sensor_cols != u_cols:
            raise ValueError("pose rotation geometry inconsistent (swapped)")
        return truth
    raise ValueError("pose rotation geometry mixed axes")


@dataclass
class GestureSimConfig:
    """ZH: 模拟手势参数（均显式可设；默认值代表一个带增益离散、轻微压力波动与噪声的
    “正常”单指划动）。 EN: Simulation gesture parameters (all explicit; defaults are a
    "normal" single-finger sweep with channel gain dispersion, mild pressure variation and noise)."""

    rate_hz: float = 100.0
    baseline_seconds: float = 1.2
    swipe_seconds: Optional[float] = None
    check_seconds: Optional[float] = None
    tail_frames: int = 8
    contact_sigma_x: float = 1.1
    contact_sigma_y: float = 1.1
    contact_dg: float = 4.0e-4
    median_r0: float = 10000.0
    baseline_spread_sigma: float = 0.18
    row_gain_range: tuple = (0.65, 1.5)
    col_gain_range: tuple = (0.65, 1.5)
    pressure_mean: float = 1.0
    pressure_variation: float = 0.12
    pressure_drift: float = 0.10
    noise_rel: float = 0.004
    baseline_noise_rel: Optional[float] = None
    crosstalk: float = 0.10
    crosstalk_row_scale: float = 0.5
    over_range_all: bool = False
    over_range_fraction: float = 0.0
    over_range_lines: tuple = ()
    bad_lines: tuple = ()                    # (("row"|"col", idx0, "invalid"|"saturated"|"zero"|"over_range"), ...)
    baseline_jitter: bool = False
    baseline_drift: bool = False
    static_contact: Optional[dict] = None    # {"row": user_row0, "col": user_col0, "sigma": 1.6, "dg": 2.6e-3, "baseline_only": False}
    dead_rows: tuple = ()
    dead_cols: tuple = ()
    synced_row_pairs: tuple = ()
    synced_col_pairs: tuple = ()
    second_contact_offset: tuple = (0.0, 0.0)   # (dy, dx) user cells
    trajectory_offset: tuple = (0.0, 0.0)       # (dy, dx) user cells
    swipe_inset: float = 0.0
    drop_rate: float = 0.0
    drop_bursts: tuple = ()
    drop_frames: tuple = ()
    check_drop_rate: Optional[float] = None
    check_drop_bursts: Optional[tuple] = None
    check_drop_frames: tuple = ()
    baseline_drop_rate: float = 0.0
    unused_mode: str = "normal"          # normal | invalid | over_range | mixed | ZH: 未接通道的模拟表现
    ghost_responses: tuple = ()          # (("row"|"col", idx0, scale), ...) unused channel ghost response
    start_seq: int = 1000
    start_us: int = 5_000_000
    board_key: str = "sim:board"
    generation: int = 7
    sid: int = 42
    direction: int = DIR_FWD
    source: str = "sim"


_BAD_CODE = {"invalid": r16.INVALID, "saturated": r16.SATURATED, "zero": 0, "over_range": r16.OVER_RANGE}


class GestureSimulator:
    """ZH: 确定性手势数据源：显式真值 -> 用户坐标接触场 -> 板端通道排列/增益/串扰/短接/
    断线 -> 电导叠加 -> R16 编解码 -> 带序号/设备时间戳/接收时间的帧。算法侧只看到帧。
    EN: Deterministic gesture source: explicit truth -> user-frame contact field -> board
    channel permutation/gain/crosstalk/short/dead-line -> conductance addition -> R16
    encode/decode -> frames with seq/device timestamp/receive time.  The algorithm sees only
    frames."""

    def __init__(self, truth: GestureTruth, config: Optional[GestureSimConfig] = None, seed: int = 0, **overrides):
        self.truth = truth
        self.cfg = replace(config or GestureSimConfig(), **overrides) if overrides else (config or GestureSimConfig())
        cfg = self.cfg
        if cfg.rate_hz <= 0:
            raise ValueError("rate_hz must be positive")
        self.seed = int(seed)
        self.rows = truth.rows
        self.cols = truth.cols
        self.ur = truth.sensor_rows
        self.uc = truth.sensor_cols
        # ZH: 只映射已连接通道；未接板端通道保留在板端 12x12 帧中但不响应接触。
        # EN: Map connected channels only; unused board channels remain in the 12x12 frames
        # but never respond to contact.
        self._conn_rows = [i for i, v in enumerate(truth.row_to_sensor) if v is not None]
        self._conn_cols = [j for j, v in enumerate(truth.col_to_sensor) if v is not None]
        self._unused_rows = [i for i in range(self.rows) if i not in self._conn_rows]
        self._unused_cols = [j for j in range(self.cols) if j not in self._conn_cols]
        self._row0 = [truth.row_to_sensor[i] - 1 for i in self._conn_rows]
        self._col0 = [truth.col_to_sensor[j] - 1 for j in self._conn_cols]
        self._xs = np.arange(self.uc, dtype=np.float64)
        self._ys = np.arange(self.ur, dtype=np.float64)
        self._dt = 1.0 / float(cfg.rate_hz)
        self._dt_us = int(round(1e6 / float(cfg.rate_hz)))
        self._rng_setup = np.random.default_rng(self.seed * 1000003 + 17)
        self._rng_noise = np.random.default_rng(self.seed * 1000003 + 29)
        self._rng_drop = np.random.default_rng(self.seed * 1000003 + 41)
        self._phase = float((self.seed % 13) * 0.37)
        self._next_seq = int(cfg.start_seq) & 0xFFFFFFFF
        self._next_us = int(cfg.start_us) & 0xFFFFFFFF
        self._next_recv = 1000.0
        self.emitted = 0
        self._build_fields()

    # ---- fields | ZH: 静态电导与增益场
    def _build_fields(self):
        cfg = self.cfg
        r0 = cfg.median_r0 * np.exp(cfg.baseline_spread_sigma * self._rng_setup.standard_normal((self.ur, self.uc)))
        g0 = 1.0 / np.maximum(r0, 1.0)
        # over-range mask in board coordinates -> user coordinates | ZH: 板端超量程掩码 -> 用户坐标
        mask = np.zeros((self.rows, self.cols), dtype=bool)
        if cfg.over_range_all:
            mask[:] = True
        if cfg.over_range_fraction > 0:
            mask |= self._rng_setup.random((self.rows, self.cols)) < float(cfg.over_range_fraction)
        for kind, idx in cfg.over_range_lines:
            k = int(idx)
            if kind == "row" and 0 <= k < self.rows:
                mask[k, :] = True
            elif kind == "col" and 0 <= k < self.cols:
                mask[:, k] = True
        user_mask = np.zeros((self.ur, self.uc), dtype=bool)
        sub_mask = mask[np.ix_(self._conn_rows, self._conn_cols)]
        if not self.truth.axis_swap:
            user_mask[np.ix_(self._row0, self._col0)] = sub_mask
        else:
            user_mask[np.ix_(self._col0, self._row0)] = sub_mask.T
        g0[user_mask] = 0.0
        self._g0_user = g0
        self._g0_board = self._map_user_to_board(g0)
        self._over_range_user = user_mask
        lo, hi = cfg.row_gain_range
        self._row_gain = self._rng_setup.uniform(float(lo), float(hi), self.rows)
        lo, hi = cfg.col_gain_range
        self._col_gain = self._rng_setup.uniform(float(lo), float(hi), self.cols)
        self._static_user = np.zeros((self.ur, self.uc), dtype=np.float64)
        sc = cfg.static_contact
        if sc:
            cx = float(sc.get("col", 0)); cy = float(sc.get("row", 0))
            sig = float(sc.get("sigma", 1.6)); dg = float(sc.get("dg", 2.6e-3))
            self._static_user = dg * np.exp(-(((self._xs[None, :] - cx) ** 2 + (self._ys[:, None] - cy) ** 2) / (2.0 * sig * sig)))
        self._static_board = self._map_user_to_board(self._static_user)
        self._static_in_active = not bool((sc or {}).get("baseline_only", False))
        self._static_board_active = self._static_board if self._static_in_active else np.zeros_like(self._static_board)
        # Unconnected board cells: fixed random finite baseline resistance (or overridden codes).
        # ZH: 未接板端单元：固定随机有限基线电阻（或按 unused_mode 覆盖为无效/超量程）。
        self._conn_mask = np.zeros((self.rows, self.cols), dtype=bool)
        self._conn_mask[np.ix_(self._conn_rows, self._conn_cols)] = True
        self._unused_r_base = np.full((self.rows, self.cols), np.nan, dtype=np.float64)
        unused_cells = ~self._conn_mask
        if np.any(unused_cells):
            self._unused_r_base[unused_cells] = cfg.median_r0 * np.exp(
                cfg.baseline_spread_sigma * self._rng_setup.standard_normal(int(unused_cells.sum())))
        self._unused_override = self._build_unused_override()

    def _build_unused_override(self) -> np.ndarray:
        """ZH: 未接通道覆盖码表（0 表示保留随机有限码）。 EN: Unused-channel override codes (0 = keep finite random code)."""
        cfg = self.cfg
        ov = np.zeros((self.rows, self.cols), dtype=np.uint16)
        mode = str(cfg.unused_mode or "normal")
        if mode == "normal" or not self._unused_rows and not self._unused_cols:
            return ov
        if mode == "invalid":
            ov[self._unused_rows, :] = r16.INVALID
            ov[:, self._unused_cols] = r16.INVALID
        elif mode == "over_range":
            ov[self._unused_rows, :] = r16.OVER_RANGE
            ov[:, self._unused_cols] = r16.OVER_RANGE
        elif mode == "mixed":
            cycle = (r16.INVALID, r16.OVER_RANGE, 0)
            for k, i in enumerate(self._unused_rows):
                ov[i, :] = cycle[k % len(cycle)]
            for k, j in enumerate(self._unused_cols):
                col_cycle = (r16.OVER_RANGE, r16.INVALID, 0)
                code = col_cycle[k % len(col_cycle)]
                for i in range(self.rows):
                    if not self._conn_mask[i, j] and ov[i, j] == 0:
                        ov[i, j] = code
        elif mode == "saturated":
            ov[self._unused_rows, :] = r16.SATURATED
            ov[:, self._unused_cols] = r16.SATURATED
        return ov

    def _apply_unused_override(self, codes: np.ndarray) -> np.ndarray:
        if self._unused_override is None:
            return codes
        mask = self._unused_override != 0
        if np.any(mask):
            codes[mask] = self._unused_override[mask]
        return codes

    def _map_user_to_board(self, arr: np.ndarray) -> np.ndarray:
        "ZH: 用户坐标场 -> 已连接板端通道子矩阵（顺序为升序板端行/列）。 EN: User-frame field -> connected board-channel submatrix (ascending board row/col order)."
        if not self.truth.axis_swap:
            return arr[np.ix_(self._row0, self._col0)]
        return arr[np.ix_(self._col0, self._row0)].T

    def _r_clean(self, G: np.ndarray) -> np.ndarray:
        G = np.maximum(np.asarray(G, dtype=np.float64), 0.0)
        R = np.where(G > 0, 1.0 / np.where(G > 0, G, 1.0), 1.0e9)
        return np.clip(R, 0.01, None)

    def _compose_codes(self, R_conn: np.ndarray, noise_rel: float, ghost_delta: Optional[np.ndarray] = None) -> np.ndarray:
        """ZH: 将已连接子矩阵电阻放回完整板端 12x12 矩阵（未接通道保留随机基线电阻），
        统一加噪声、R16 编码、坏线覆盖与未接通道覆盖；ghost_delta 为未接通道的疑似响应电导增量。
        EN: Put connected-submatrix resistances back into the full board matrix (unused channels
        keep random baseline resistances), then add noise, R16-encode, apply bad-line and
        unused overrides; ghost_delta is a suspect conductance increment on unused channels."""
        R = self._unused_r_base.copy()
        R[np.ix_(self._conn_rows, self._conn_cols)] = R_conn
        if ghost_delta is not None:
            unused_cells = ~self._conn_mask
            if np.any(unused_cells):
                G_unused = 1.0 / np.maximum(R, 0.01) + np.where(unused_cells, ghost_delta, 0.0)
                R = np.where(unused_cells, 1.0 / np.maximum(G_unused, 1e-9), R)
        if noise_rel > 0:
            R = R * (1.0 + noise_rel * self._rng_noise.standard_normal(R.shape))
        R = np.clip(R, 0.01, None)
        codes = self._apply_bad_lines(encode_ohms_array(R))
        return self._apply_unused_override(codes)

    def _point_field(self, x: float, y: float, dg: float, sigma_x: Optional[float] = None,
                     sigma_y: Optional[float] = None) -> np.ndarray:
        cfg = self.cfg
        sx = cfg.contact_sigma_x if sigma_x is None else sigma_x
        sy = cfg.contact_sigma_y if sigma_y is None else sigma_y
        gx = np.exp(-0.5 * ((self._xs - x) / max(1e-6, sx)) ** 2)
        gy = np.exp(-0.5 * ((self._ys - y) / max(1e-6, sy)) ** 2)
        return dg * np.outer(gy, gx)

    def _pressure(self, u: float) -> float:
        cfg = self.cfg
        p = cfg.pressure_mean * (1.0 + cfg.pressure_variation * math.sin(2.0 * math.pi * 1.3 * u + self._phase)
                                 + cfg.pressure_drift * (u - 0.5))
        return max(0.2, p)

    def _blur_board(self, D: np.ndarray) -> np.ndarray:
        """ZH: 对称邻线串扰模糊。当前在用户/传感器坐标（映射到板端通道之前）施加，代表相邻
        传感器线之间的耦合；板端通道之间的刚性短接则在映射之后用 synced pairs 表示。
        这样随机接线不会把无关通道的强响应尾巴混入本通道（否则“串扰”与接线排列纠缠，
        无法单独评估）。这是简化模型，真实板端相邻引脚串扰需实物验证。
        EN: Symmetric adjacent-line crosstalk blur.  It is applied in user/sensor coordinates
        (before mapping to board channels), representing coupling between adjacent sensor
        lines; rigid board-channel shorts are applied after mapping via synced pairs.  This
        keeps random wiring from mixing unrelated channels' strong tails into a channel (which
        would entangle crosstalk with permutation); a simplified model - real adjacent-pin
        crosstalk needs hardware validation."""
        cfg = self.cfg
        xc = float(cfg.crosstalk)
        xr = float(cfg.crosstalk) * float(cfg.crosstalk_row_scale)
        out = D
        if xc > 0:
            pad = np.pad(out, ((0, 0), (1, 1)), mode="edge")
            sm = 0.5 * (pad[:, :-2] + pad[:, 2:])
            out = (1.0 - xc) * out + xc * sm
        if xr > 0:
            pad = np.pad(out, ((1, 1), (0, 0)), mode="edge")
            sm = 0.5 * (pad[:-2, :] + pad[2:, :])
            out = (1.0 - xr) * out + xr * sm
        return out

    def _apply_bad_lines(self, codes: np.ndarray) -> np.ndarray:
        for kind, idx, mode in self.cfg.bad_lines:
            code = _BAD_CODE.get(str(mode), r16.INVALID)
            k = int(idx)
            if kind == "row" and 0 <= k < self.rows:
                codes[k, :] = code
            elif kind == "col" and 0 <= k < self.cols:
                codes[:, k] = code
        return codes

    def _r_from_g(self, G: np.ndarray, noise_rel: float) -> np.ndarray:
        G = np.maximum(np.asarray(G, dtype=np.float64), 0.0)
        R = np.where(G > 0, 1.0 / np.where(G > 0, G, 1.0), 1.0e9)
        if noise_rel > 0:
            R = R * (1.0 + noise_rel * self._rng_noise.standard_normal(R.shape))
        return np.clip(R, 0.01, None)

    # ---- clock/frame emission | ZH: 时钟与帧输出
    def _next_clock(self):
        seq = self._next_seq & 0xFFFFFFFF
        us = self._next_us & 0xFFFFFFFF
        recv = self._next_recv
        self._next_seq = (self._next_seq + 1) & 0xFFFFFFFF
        self._next_us = (self._next_us + self._dt_us) & 0xFFFFFFFF
        self._next_recv += self._dt
        return seq, us, recv

    def _emit_codes(self, codes: np.ndarray) -> GestureFrame:
        seq, us, recv = self._next_clock()
        self.emitted += 1
        cfg = self.cfg
        return GestureFrame(codes=codes.astype(np.uint16), rows=self.rows, cols=self.cols, seq=seq,
                            device_us=us, recv_mono=recv, recv_wall=1_700_000_000.0 + recv,
                            board_key=cfg.board_key, generation=cfg.generation, sid=cfg.sid,
                            direction=cfg.direction, source=cfg.source)

    def _advance(self):
        self._next_clock()

    # ---- baseline | ZH: 基线
    def baseline_frames(self) -> list:
        cfg = self.cfg
        n = max(2, int(round(cfg.baseline_seconds * cfg.rate_hz)))
        if cfg.baseline_seconds >= 1.0:
            n = max(n, 11)
        noise = cfg.baseline_noise_rel if cfg.baseline_noise_rel is not None else (0.22 if cfg.baseline_jitter else cfg.noise_rel)
        frames = []
        for i in range(n):
            u = i / max(1, n)
            G = self._g0_user + self._static_user
            if cfg.baseline_drift:
                G = G / (1.0 + 0.8 * u)
            R_user = self._r_clean(G)
            R_conn = self._map_user_to_board(R_user)
            codes = self._compose_codes(R_conn, noise)
            if cfg.baseline_drop_rate > 0 and self._rng_drop.random() < cfg.baseline_drop_rate:
                self._advance()
                continue
            frames.append(self._emit_codes(codes))
        return frames

    # ---- path evaluation | ZH: 轨迹
    def _path_xy(self, path: str, motion_axis: str, reverse: bool, u: float) -> tuple:
        ur, uc = self.ur, self.uc
        cfg = self.cfg
        dy0, dx0 = cfg.trajectory_offset
        if path == "straight":
            inset = float(cfg.swipe_inset)
            if motion_axis == "horizontal":
                x0, x1 = -0.5 + inset, uc - 0.5 - inset
                x = x0 + (x1 - x0) * u
                if reverse:
                    x = x1 - (x1 - x0) * u
                return x, (ur - 1) / 2.0 + dy0
            y0, y1 = -0.5 + inset, ur - 0.5 - inset
            y = y0 + (y1 - y0) * u
            if reverse:
                y = y1 - (y1 - y0) * u
            return (uc - 1) / 2.0 + dx0, y
        if path == "backtrack":
            if u <= 0.45:
                x = -0.5 + uc * (u / 0.45)
            elif u <= 0.85:
                x = (uc - 0.5) - (uc - 1.5) * ((u - 0.45) / 0.40)
            else:
                x = 1.0
            return x, (ur - 1) / 2.0 + dy0
        if path in ("l", "l_mirrored", "l_reversed", "horizontal", "vertical"):
            if path == "horizontal":
                return -0.5 + uc * u, (ur - 1) / 2.0
            if path == "vertical":
                return (uc - 1) / 2.0, -0.5 + ur * u
            # ZH: L 形路径沿“顶行单元格中心”和“最右列单元格中心”走：左上角外侧 -> 顶行最右
            # -> 最右列底部外侧。这样边缘行/列在各自被垂直跨过时形成清晰主峰，避免贴着阵列
            # 外沿走导致首两行/末两列主区间被拉平；起点/终点仍覆盖左上/右下端点。
            # EN: The L path runs along the top row cell centres and the rightmost column cell
            # centres: left of the top-left -> right end of the top row -> below the bottom of
            # the rightmost column.  Edge rows/cols then get a clean main lobe when crossed
            # perpendicularly instead of having their primary intervals flattened by running
            # outside the array; the start/end still cover the top-left/bottom-right endpoints.
            span_cells = max(1.0, (uc - 0.5) + (ur - 0.5))
            t1 = (uc - 0.5) / span_cells
            if path == "l":
                if u <= t1:
                    return -0.5 + (uc - 0.5) * (u / t1), 0.0
                return uc - 1.0, (ur - 0.5) * ((u - t1) / max(1e-9, 1 - t1))
            if path == "l_mirrored":
                if u <= t1:
                    return (uc - 0.5) - (uc - 0.5) * (u / t1), 0.0
                return -0.5, (ur - 0.5) * ((u - t1) / max(1e-9, 1 - t1))
            # l_reversed: bottom-right -> top-right -> top-left | ZH: 右下 -> 右上 -> 左上
            t1v = (ur - 0.5) / span_cells
            if u <= t1v:
                return uc - 1.0, (ur - 0.5) - (ur - 0.5) * (u / t1v)
            return (uc - 0.5) - (uc - 0.5) * ((u - t1v) / max(1e-9, 1 - t1v)), 0.0
        return (uc - 1) / 2.0, (ur - 1) / 2.0

    def _active_codes(self, x: float, y: float, u: float) -> np.ndarray:
        cfg = self.cfg
        p = self._pressure(u)
        dg = cfg.contact_dg * p
        field = self._point_field(x, y, dg)
        dy2, dx2 = cfg.second_contact_offset
        if dx2 or dy2:
            field = field + self._point_field(x + dx2, y + dy2, dg)
        if cfg.crosstalk > 0:
            field = self._blur_board(field)
        D_conn = self._map_user_to_board(field)
        D_conn = D_conn * self._row_gain[self._conn_rows][:, None] * self._col_gain[self._conn_cols][None, :]
        D = np.zeros((self.rows, self.cols), dtype=np.float64)
        D[np.ix_(self._conn_rows, self._conn_cols)] = D_conn
        for a, b in cfg.synced_col_pairs:
            ia, ib = int(a), int(b)
            if 0 <= ia < self.cols and 0 <= ib < self.cols:
                avg = 0.5 * (D[:, ia] + D[:, ib])
                D[:, ia] = avg
                D[:, ib] = avg
        for a, b in cfg.synced_row_pairs:
            ia, ib = int(a), int(b)
            if 0 <= ia < self.rows and 0 <= ib < self.rows:
                avg = 0.5 * (D[ia, :] + D[ib, :])
                D[ia, :] = avg
                D[ib, :] = avg
        for j in cfg.dead_cols:
            if 0 <= int(j) < self.cols:
                D[:, int(j)] = 0.0
        for i in cfg.dead_rows:
            if 0 <= int(i) < self.rows:
                D[int(i), :] = 0.0
        # ZH: 未接通道的疑似响应（ghost）必须以电导增量真正进入 R16 码，否则“疑似多余”无法被观测。
        # EN: Suspect responses on unused channels (ghost) must really enter R16 codes as
        # conductance increments; otherwise "extra channel" evidence is unobservable.
        ghost = None
        if cfg.ghost_responses:
            ghost = np.zeros_like(D)
            base = D[np.ix_(self._conn_rows, self._conn_cols)]
            for kind, idx, scale in cfg.ghost_responses:
                k = int(idx)
                if kind == "row" and k not in self._conn_rows and 0 <= k < self.rows:
                    ghost[k, self._conn_cols] = float(scale) * np.max(base, axis=0)
                elif kind == "col" and k not in self._conn_cols and 0 <= k < self.cols:
                    ghost[self._conn_rows, k] = float(scale) * np.max(base, axis=1)
            if not np.any(ghost):
                ghost = None
        D_conn2 = D[np.ix_(self._conn_rows, self._conn_cols)]
        G = self._g0_board + self._static_board_active + D_conn2
        R_conn = self._r_clean(G)
        return self._compose_codes(R_conn, cfg.noise_rel, ghost)

    def _quiet_codes(self) -> np.ndarray:
        "ZH: 抬手后的静止帧（仍包含持续存在的常压场，若有）。 EN: Quiet frame after lift (still includes a persistent constant-pressure field, if any)."
        G = self._g0_board + self._static_board_active
        R_conn = self._r_clean(G)
        return self._compose_codes(R_conn, self.cfg.noise_rel)

    def _drop_set(self, n: int, rate, bursts, explicit) -> set:
        cfg = self.cfg
        r = cfg.drop_rate if rate is None else float(rate)
        b = cfg.drop_bursts if bursts is None else tuple(bursts)
        e = cfg.drop_frames if explicit is None else tuple(explicit)
        drop: set = set()
        if r > 0:
            for i in range(n):
                if self._rng_drop.random() < r:
                    drop.add(i)
        for a, bnd in b:
            drop |= set(range(max(0, int(float(a) * n)), min(n, int(math.ceil(float(bnd) * n)))))
        for i in e:
            ii = int(i)
            if 0 <= ii < n:
                drop.add(ii)
        return drop

    def swipe_frames(self, motion_axis: str = "horizontal", *, reverse: bool = False,
                     seconds: Optional[float] = None, path: str = "straight",
                     drop_rate=None, drop_bursts=None, drop_frames=None) -> list:
        """ZH: 生成一次直线/回退划动（横向跨列、纵向跨行；reverse 反向；inset 可模拟漏边）。
        EN: Generate one straight/backtrack swipe (horizontal across cols, vertical across
        rows; reverse flips motion; inset simulates missed edges)."""
        cfg = self.cfg
        if seconds is None:
            if cfg.swipe_seconds is not None:
                seconds = cfg.swipe_seconds
            else:
                lines = self.uc if motion_axis == "horizontal" else self.ur
                seconds = recommended_swipe_seconds(lines, cfg.rate_hz) or 2.0
        n = max(2, int(round(float(seconds) * cfg.rate_hz)))
        total_t = n * self._dt
        drop = self._drop_set(n, drop_rate, drop_bursts, drop_frames)
        frames: list = []
        for i in range(n):
            if i in drop:
                self._advance()
                continue
            u = i / float(n)
            x, y = self._path_xy(path, motion_axis, bool(reverse), u)
            frames.append(self._emit_codes(self._active_codes(x, y, u)))
        quiet = self._quiet_codes()
        for _ in range(max(0, int(cfg.tail_frames))):
            frames.append(self._emit_codes(quiet.copy()))
        return frames

    def check_frames(self, motion: str = "l", *, seconds: Optional[float] = None,
                     drop_rate=None, drop_bursts=None, drop_frames=None) -> list:
        """ZH: 生成独立 L 形核对划动（或指定错误路径用于核对失败用例）。 EN: Generate the independent L-path check swipe (or a deliberately wrong path for failure cases)."""
        cfg = self.cfg
        if seconds is None:
            seconds = cfg.check_seconds if cfg.check_seconds is not None else (
                recommended_check_seconds(self.ur, self.uc, cfg.rate_hz) or 2.0)
        n = max(2, int(round(float(seconds) * cfg.rate_hz)))
        r = cfg.check_drop_rate if drop_rate is None else drop_rate
        b = cfg.check_drop_bursts if drop_bursts is None else drop_bursts
        e = cfg.check_drop_frames if drop_frames is None else drop_frames
        drop = self._drop_set(n, r, b, e)
        frames: list = []
        for i in range(n):
            if i in drop:
                self._advance()
                continue
            u = i / float(n)
            x, y = self._path_xy(motion, "horizontal" if motion in ("l", "l_mirrored", "horizontal") else "vertical", False, u)
            frames.append(self._emit_codes(self._active_codes(x, y, u)))
        quiet = self._quiet_codes()
        for _ in range(max(0, int(cfg.tail_frames))):
            frames.append(self._emit_codes(quiet.copy()))
        return frames


# ---------------------------------------------------------------------------
# Scenario runner + evidence metrics | ZH: 场景执行与证据统计（算法侧只看帧）
# ---------------------------------------------------------------------------
def _perm(seed: int, n: int, tag: int) -> list:
    rng = np.random.default_rng(int(seed) * 7919 + int(tag))
    return [int(v) for v in rng.permutation(np.arange(1, n + 1))]


DEFAULT_TRAINING_STEPS = [
    {"axis": AXIS_HORIZONTAL, "motion": "horizontal"},
    {"axis": AXIS_VERTICAL, "motion": "vertical"},
]


def _small_truth(board_rows: int, board_cols: int, connected_rows, connected_cols,
                 seed: int, *, axis_swap: bool = False) -> "GestureTruth":
    "ZH: 大板接小阵列真值：未接板端通道为 None，已接通道的值为 1..已接数 的随机排列。 EN: Small-sensor-on-larger-board truth: unused board channels are None; connected values are a random permutation of 1..connected_count."
    conn_r = [int(v) for v in connected_rows]
    conn_c = [int(v) for v in connected_cols]
    rp = _perm(seed, len(conn_r), 1)
    cp = _perm(seed, len(conn_c), 2)
    r2s = [None] * board_rows
    c2s = [None] * board_cols
    for ch, v in zip(conn_r, rp):
        r2s[ch - 1] = int(v)
    for ch, v in zip(conn_c, cp):
        c2s[ch - 1] = int(v)
    return GestureTruth(rows=board_rows, cols=board_cols, row_to_sensor=tuple(r2s),
                        col_to_sensor=tuple(c2s), axis_swap=bool(axis_swap))


def _scenario_spec(name: str, seed: int) -> dict:
    """ZH: 场景定义：显式真值 + 模拟参数 + 训练/核对计划 + 期望（是否应自动应用/应正确）。
    EN: Scenario definition: explicit truth + simulation parameters + training/check plan +
    expectations (should auto-apply / should be correct)."""
    rows, cols = 12, 12
    rate = 100.0
    sim_over: dict = {}
    steps = [dict(s) for s in DEFAULT_TRAINING_STEPS]
    check = {"motion": "l"}
    confirm_swap = True
    previous = None
    baseline_only = False
    expected: dict = {"auto": True, "correct": True}
    seeds = 30
    notes = ""
    truth_kind = "random"
    native_axis_swap = False
    rotation = 0
    rp = None
    cp = None
    small_conn = None          # (connected_rows, connected_cols) for small sensor on larger board
    small_swap = False
    policy_kwargs: dict = {}

    if name == "ref_12x12_100hz_2s":
        rate = 100.0
        notes = "reference: 12x12@100Hz, 2s each; expect full mapping correct 30/30 and auto-apply"
    elif name == "ref_12x12_10hz_5s":
        rate = 10.0
        notes = "reference: 12x12@10Hz, suggested 5s each; expect full correct 30/30"
    elif name == "ref_32x32_10hz_2s":
        rows = cols = 32; rate = 10.0
        sim_over["swipe_seconds"] = 2.0
        expected = {"auto": False, "reasons_any": ["spacing", "too_fast", "samples"], "wrong_auto": 0}
        notes = "reference: 32x32@10Hz, 2s swipe is too fast; spacing/samples must block auto-apply 30/30"
    elif name == "ref_32x32_10hz_13s":
        rows = cols = 32; rate = 10.0
        notes = "reference: 32x32@10Hz, 13s each; expect full correct 30/30 and auto-apply"
    elif name == "ref_12x12_missing_column":
        rate = 100.0
        sim_over["dead_cols"] = (5,)
        expected = {"auto": False, "reasons_any": ["missing_channels"], "wrong_auto": 0, "mapping_complete": False}
        notes = "reference: one column channel dead; missing coverage must block auto-apply 30/30"
    elif name == "nonsquare_12x20_100hz":
        rows, cols = 12, 20; rate = 100.0
        notes = "non-square: 12 rows x 20 cols random permutations; horizontal needs 20 lines (still 2s min)"
    elif name == "cycle3_12x12":
        rp = [3, 1, 2] + list(range(4, 13))
        cp = [2, 3, 1] + list(range(4, 13))
        truth_kind = "explicit"
        notes = "non-self-inverse 3-cycles on rows and cols; passing order must be inverted (C3,C1,C2 -> [2,3,1])"
    elif name == "full_reverse_12x12":
        rp = list(range(12, 0, -1)); cp = list(range(12, 0, -1)); truth_kind = "explicit"
        notes = "both axes completely reversed"
    elif name == "direction_rev_12x12":
        sim_over["direction"] = DIR_REV
        notes = "frames carry REV direction; raw DATA is already logical, no extra transpose allowed"
    elif name == "axis_swap_12x12":
        truth_kind = "axis_swap"
        notes = "whole-group axis swap truth; candidate must report axis_swap with swapped dimensions and require confirmation"
    elif name == "pose_rotation_cycle":
        truth_kind = "pose"
        notes = "device/screen rotation cycle 0/90/180/270; 90/270 give axis-swap candidates, 180 reverses both axes"
    elif name == "reverse_retry_motion_12x12":
        steps = [{"axis": AXIS_HORIZONTAL, "motion": "horizontal", "motion_reverse": True, "reverse_flag": True},
                 {"axis": AXIS_VERTICAL, "motion": "vertical", "motion_reverse": True, "reverse_flag": True}]
        notes = "user swiped right-to-left / bottom-to-top following reverse retry prompts; order reversed then inverted"
    elif name == "wrong_motion_direction_12x12":
        steps = [{"axis": AXIS_HORIZONTAL, "motion": "horizontal", "motion_reverse": True, "reverse_flag": False},
                 {"axis": AXIS_VERTICAL, "motion": "vertical"}]
        expected = {"auto": False, "correct": False, "check_passed": False, "wrong_auto": 0,
                    "check_reasons_any": ["check_axis_reversed"]}
        notes = "user swiped opposite to the instructed direction for horizontal; training is mirrored; independent L check must fail and ask to redo"
    elif name == "retry_reverse_agree_12x12":
        steps = [{"axis": AXIS_HORIZONTAL, "motion": "horizontal"},
                 {"axis": AXIS_HORIZONTAL, "motion": "horizontal", "motion_reverse": True, "reverse_flag": True},
                 {"axis": AXIS_VERTICAL, "motion": "vertical"}]
        expected = {"auto": True, "correct": True, "merge_status": "agree", "retries": 1}
        notes = "forward + reverse retry agree; merge upgrades confidence; one extra retry swipe"
    elif name == "retry_conflict_12x12":
        steps = [{"axis": AXIS_HORIZONTAL, "motion": "horizontal"},
                 {"axis": AXIS_HORIZONTAL, "motion": "horizontal", "motion_reverse": False, "reverse_flag": True},
                 {"axis": AXIS_VERTICAL, "motion": "vertical"}]
        expected = {"auto": False, "reasons_any": ["merge_conflict"], "merge_status": "conflict", "wrong_auto": 0,
                    "retries": 1}
        notes = "second run claimed reverse but moved forward -> conflict; both candidate orders kept, no tie-break"
    elif name == "wrong_axis_swipe_12x12":
        steps = [{"axis": AXIS_HORIZONTAL, "motion": "vertical"},
                 {"axis": AXIS_VERTICAL, "motion": "vertical"}]
        check = None
        expected = {"auto": False, "reasons_any": ["axis_conflict"], "wrong_auto": 0}
        notes = "both runs swept vertical (user ignored horizontal prompt); axis conflict must block"
    elif name == "two_fingers_x_12x12":
        sim_over["second_contact_offset"] = (0.0, 3.0)
        expected = {"auto": False, "reasons_any": ["multiple_contacts", "backtrack"], "wrong_auto": 0}
        notes = "two fingers side-by-side along the path (x offset 3 cells)"
    elif name == "two_fingers_y_12x12":
        sim_over["trajectory_offset"] = (-3.0, 0.0)
        sim_over["second_contact_offset"] = (6.0, 0.0)
        expected = {"auto": False, "reason_any": ["multiple_contacts"], "reasons_any": ["multiple_contacts", "width"], "wrong_auto": 0}
        notes = "two fingers on different rows (y=2.5 and y=8.5) moving together"
    elif name == "backtrack_12x12":
        steps[0]["path"] = "backtrack"
        expected = {"auto": False, "reasons_any": ["backtrack", "multiple_contacts"], "wrong_auto": 0}
        notes = "single finger sweeps across then backtracks without lifting"
    elif name == "synced_pair_12x12":
        sim_over["synced_col_pairs"] = ((4, 5),)
        expected = {"auto": False, "reasons_any": ["synchronized", "rigid_short", "spacing"], "wrong_auto": 0}
        notes = "two adjacent column channels always respond identically (rigid short)"
    elif name == "wide_contact_12x12":
        sim_over["contact_sigma_x"] = 3.2
        sim_over["contact_sigma_y"] = 3.2
        expected = {"auto": False, "wrong_auto": 0}
        notes = "wide finger pad (sigma 3.2 cells) blurs adjacent lines"
    elif name == "narrow_contact_12x12":
        sim_over["contact_sigma_x"] = 0.65
        sim_over["contact_sigma_y"] = 0.65
        expected = {"auto": True, "correct": True}
        notes = "narrow contact (sigma 0.65 cell)"
    elif name == "pressure_unstable_12x12":
        sim_over["pressure_variation"] = 0.25
        sim_over["pressure_drift"] = 0.20
        expected = {"auto": True, "correct": True}
        notes = "strong pressure variation + drift across each swipe"
    elif name == "trajectory_offset_12x12":
        sim_over["trajectory_offset"] = (-2.0, 0.0)
        expected = {"auto": True, "correct": True}
        notes = "horizontal trajectory offset 2 cells above the midline"
    elif name == "late_start_edges_12x12":
        sim_over["swipe_inset"] = 1.0
        expected = {"auto": False, "reasons_any": ["endpoint"], "wrong_auto": 0}
        notes = "swipe starts/ends 1 cell inside the edges; edge peaks truncated -> endpoint review"
    elif name == "missed_edge_12x12":
        sim_over["swipe_inset"] = 4.5
        expected = {"auto": False, "reasons_any": ["missing_channels"], "wrong_auto": 0}
        notes = "swipe starts/ends far inside; several edge channels never detected"
    elif name == "local_dropout_burst_12x12":
        sim_over["drop_bursts"] = ((0.40, 0.58),)
        expected = {"auto": False, "reasons_any": ["local_gap", "continuity"], "wrong_auto": 0}
        notes = "18% of contact frames dropped in one local burst; total frame count remains high"
    elif name == "random_dropout_10pct_12x12":
        sim_over["drop_rate"] = 0.10
        sim_over["drop_bursts"] = ()
        expected = {"auto": None, "correct": None, "wrong_auto": 0}
        notes = "10% random frame drops across training and check; measured (may fail local gap/check)"
    elif name == "high_R_baseline_30pct":
        sim_over["over_range_fraction"] = 0.30
        expected = {"auto": True, "correct": True, "baseline_ok": True,
                    "baseline_warnings_any": ["baseline_over_range"]}
        notes = "30% baseline cells out of range (>100MOhm); conservative lower bound + quality marks"
    elif name == "high_R_baseline_all":
        sim_over["over_range_all"] = True
        expected = {"auto": True, "correct": True, "baseline_ok": True,
                    "baseline_warnings_any": ["baseline_over_range"]}
        notes = "all baseline cells out of range; conservative lower bound against 100MOhm"
    elif name == "wrap_clock_12x12":
        sim_over["start_seq"] = 0xFFFFFFF4
        sim_over["start_us"] = 0xFFFFE000
        expected = {"auto": True, "correct": True}
        notes = "seq and device_us wrap across 2^32 during baseline/swipes/check"
    elif name == "old_preset_12x12":
        previous = {"row_to_sensor": [2, 1, 4, 3, 5, 6, 7, 8, 9, 10, 11, 12],
                    "col_to_sensor": [1, 2, 3, 5, 4, 6, 7, 8, 9, 10, 11, 12], "axis_swap": False}
        expected = {"auto": True, "correct": True, "changed_min": 1}
        notes = "existing non-identity preset; candidate shows changed lines vs preset"
    elif name == "baseline_bad_line":
        sim_over["bad_lines"] = (("row", 5, "invalid"),)
        baseline_only = True
        steps = []
        check = None
        expected = {"auto": False, "baseline_ok": False, "baseline_reasons_any": ["baseline_bad_lines"]}
        notes = "one row line invalid during baseline; report the line position and ask to check wiring"
    elif name == "baseline_jitter":
        sim_over["baseline_jitter"] = True
        baseline_only = True
        steps = []
        check = None
        expected = {"auto": False, "baseline_ok": False, "baseline_reasons_any": ["baseline_jitter"]}
        notes = "baseline resistance jitter (about 22%) -> baseline rejected with positions"
    elif name == "baseline_drift":
        sim_over["baseline_drift"] = True
        baseline_only = True
        steps = []
        check = None
        expected = {"auto": False, "baseline_ok": False, "baseline_reasons_any": ["baseline_unstable"]}
        notes = "baseline drifts during the stationary window -> unstable/re-collect"
    elif name == "baseline_constant_pressure":
        sim_over["static_contact"] = {"row": 2, "col": 8, "sigma": 1.6, "dg": 2.6e-3}
        baseline_only = True
        steps = []
        check = None
        expected = {"auto": False, "baseline_ok": False, "baseline_reasons_any": ["baseline_pressure_suspect"]}
        notes = "finger resting on the array during baseline -> suspect constant pressure, relax hand"
    elif name == "baseline_too_short":
        sim_over["baseline_seconds"] = 0.5
        baseline_only = True
        steps = []
        check = None
        expected = {"auto": False, "baseline_ok": False, "baseline_reasons_any": ["baseline_too_short"]}
        notes = "only about 0.5 s of baseline at 100 Hz (>10 frames, but <1 s)"
    elif name == "baseline_few_frames":
        sim_over["baseline_seconds"] = 0.08
        baseline_only = True
        steps = []
        check = None
        expected = {"auto": False, "baseline_ok": False, "baseline_reasons_any": ["baseline_frames"]}
        notes = "fewer than 10 usable baseline frames"
    elif name == "small_9x9_known_12x12":
        # 13: 9x9 on 12x12 with known connected sets (rows 6/9/11, cols 3/8/11 unused)
        small_conn = ([1, 2, 3, 4, 5, 7, 8, 10, 12], [1, 2, 4, 5, 6, 7, 9, 10, 12])
        policy_kwargs = {"connected_rows": small_conn[0], "connected_cols": small_conn[1]}
        expected = {"auto": True, "correct": True, "sensor_size": [9, 9], "unused_required": False,
                    "auto_after_unused_confirm": True, "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small array: 9x9 on 12x12 with known active rows/cols; full 9x9 order correct and auto after check"
    elif name == "small_9x9_unknown_12x12":
        # 13: target size only; unused channels 3+3 detected and MUST be confirmed, never silently chosen
        small_conn = ([1, 2, 3, 4, 5, 7, 8, 10, 12], [1, 2, 4, 5, 6, 7, 9, 10, 12])
        policy_kwargs = {"target_rows": 9, "target_cols": 9}
        expected = {"auto": False, "correct": True, "unused_required": True,
                    "auto_after_unused_confirm": True, "check_passed": True,
                    "wrong_auto": 0, "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small array: target 9x9 with unknown active sets; 3+3 unused candidates need explicit confirmation; after confirm + check auto"
    elif name == "small_9x9_unknown_missing_col":
        small_conn = ([1, 2, 3, 4, 5, 7, 8, 10, 12], [1, 2, 4, 5, 6, 7, 9, 10, 12])
        policy_kwargs = {"target_rows": 9, "target_cols": 9}
        sim_over["dead_cols"] = (4,)      # board col 5 is a connected line
        expected = {"auto": False, "correct": False, "mapping_complete": False,
                    "reasons_any": ["missing_channels"], "unused_required": True,
                    "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small array: one connected column dead -> coverage missing_channels, never auto-applied"
    elif name == "small_9x9_unknown_extra_ghost":
        small_conn = ([1, 2, 3, 4, 5, 7, 8, 10, 12], [1, 2, 4, 5, 6, 7, 9, 10, 12])
        policy_kwargs = {"target_rows": 9, "target_cols": 9}
        sim_over["ghost_responses"] = (("col", 2, 1.2),)   # unused board col 3 responds
        expected = {"auto": False, "correct": False, "mapping_complete": False,
                    "reasons_any": ["extra_channels"], "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small array: unused board column ghosts a strong response -> extra_channels blocks; never silently picked"
    elif name == "small_9x9_unknown_unused_overrange":
        small_conn = ([1, 2, 3, 4, 5, 7, 8, 10, 12], [1, 2, 4, 5, 6, 7, 9, 10, 12])
        policy_kwargs = {"target_rows": 9, "target_cols": 9}
        sim_over["unused_mode"] = "over_range"
        expected = {"auto": False, "correct": True, "unused_required": True,
                    "auto_after_unused_confirm": True, "baseline_ok": True,
                    "baseline_warnings_any": ["baseline_over_range"],
                    "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small array: unused channels over-range at baseline are excluded (warning only); mapping + unused confirm still work"
    elif name == "small_9x9_axis_swap_12x12":
        small_conn = ([1, 2, 3, 4, 5, 7, 8, 10, 12], [1, 2, 4, 5, 6, 7, 9, 10, 12])
        policy_kwargs = {"target_rows": 9, "target_cols": 9}
        small_swap = True
        expected = {"auto": False, "correct": True, "unused_required": True, "axis_swap": True,
                    "auto_after_unused_confirm": True, "check_passed": True,
                    "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small array: whole-axis swap on 9x9/12x12; candidate reports swapped dims + unused sets, requires confirmation"
    elif name == "small_8x10_known_12x12":
        small_conn = ([2, 4, 5, 7, 8, 9, 10, 12], [1, 2, 3, 4, 5, 6, 8, 9, 10, 12])
        policy_kwargs = {"connected_rows": small_conn[0], "connected_cols": small_conn[1]}
        expected = {"auto": True, "correct": True, "sensor_size": [8, 10], "unused_required": False,
                    "auto_after_unused_confirm": True, "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small non-square array 8x10 (8 rows, 10 cols) on 12x12 with known sets; sensor dims preserved"
    elif name == "small_9x9_known_ghost_unused":
        small_conn = ([1, 2, 3, 4, 5, 7, 8, 10, 12], [1, 2, 4, 5, 6, 7, 9, 10, 12])
        policy_kwargs = {"connected_rows": small_conn[0], "connected_cols": small_conn[1]}
        sim_over["ghost_responses"] = (("col", 2, 1.2),)
        expected = {"auto": False, "correct": True, "reasons_any": ["extra_channels"],
                    "auto_after_unused_confirm": False, "wrong_auto_after_unused_confirm": 0}
        seeds = 20
        notes = "small array: known sets + ghost on an unused column -> connected mapping still right, but extra_channels blocks auto-apply; no auto-rebind"
    else:
        raise KeyError("unknown scenario: " + str(name))

    if truth_kind == "explicit" and rp is not None and cp is not None:
        truth = GestureTruth.from_permutations(rows, cols, rp, cp)
    elif truth_kind == "axis_swap":
        truth = GestureTruth(rows=rows, cols=cols, row_to_sensor=_perm(seed, rows, 1),
                             col_to_sensor=_perm(seed, cols, 2), axis_swap=True)
    elif truth_kind == "pose":
        rotation = [0, 90, 180, 270][seed % 4]
        truth = user_truth_for_pose(rows, cols, _perm(seed, rows, 1), _perm(seed, cols, 2),
                                    native_axis_swap=False, rotation=rotation)
    elif small_conn is not None:
        truth = _small_truth(rows, cols, small_conn[0], small_conn[1], seed, axis_swap=small_swap)
    else:
        truth = GestureTruth.from_permutations(rows, cols, _perm(seed, rows, 1), _perm(seed, cols, 2))
    sim_cfg = GestureSimConfig(rate_hz=rate, **sim_over)
    sim = GestureSimulator(truth, sim_cfg, seed=seed + 1)
    return {"name": name, "seed": seed, "truth": truth, "sim": sim, "steps": steps, "check": check,
            "confirm_swap": confirm_swap, "previous_mapping": previous, "baseline_only": baseline_only,
            "expected": expected, "seeds": seeds, "notes": notes, "rotation": rotation,
            "policy_kwargs": dict(policy_kwargs), "small": small_conn is not None,
            "spec": {"rows": rows, "cols": cols, "rate_hz": rate, "sim": sim_over}}


SCENARIO_SEEDS = {
    "ref_12x12_100hz_2s": 30, "ref_12x12_10hz_5s": 30, "ref_32x32_10hz_2s": 30,
    "ref_32x32_10hz_13s": 30, "ref_12x12_missing_column": 30, "nonsquare_12x20_100hz": 30,
    "cycle3_12x12": 30, "full_reverse_12x12": 30, "direction_rev_12x12": 30,
    "axis_swap_12x12": 30, "pose_rotation_cycle": 30, "reverse_retry_motion_12x12": 30,
    "wrong_motion_direction_12x12": 30, "retry_reverse_agree_12x12": 30,
    "retry_conflict_12x12": 30, "wrong_axis_swipe_12x12": 30, "two_fingers_x_12x12": 30,
    "two_fingers_y_12x12": 30, "backtrack_12x12": 30, "synced_pair_12x12": 30,
    "wide_contact_12x12": 30, "narrow_contact_12x12": 30, "pressure_unstable_12x12": 30,
    "trajectory_offset_12x12": 30, "late_start_edges_12x12": 30, "missed_edge_12x12": 30,
    "local_dropout_burst_12x12": 30, "random_dropout_10pct_12x12": 30,
    "high_R_baseline_30pct": 30, "high_R_baseline_all": 30, "wrap_clock_12x12": 30,
    "old_preset_12x12": 30, "baseline_bad_line": 30, "baseline_jitter": 30,
    "baseline_drift": 30, "baseline_constant_pressure": 30, "baseline_too_short": 30,
    "baseline_few_frames": 30,
    "small_9x9_known_12x12": 20, "small_9x9_unknown_12x12": 20,
    "small_9x9_unknown_missing_col": 20, "small_9x9_unknown_extra_ghost": 20,
    "small_9x9_unknown_unused_overrange": 20, "small_9x9_axis_swap_12x12": 20,
    "small_8x10_known_12x12": 20, "small_9x9_known_ghost_unused": 20,
}

SCENARIO_ORDER = list(SCENARIO_SEEDS.keys())


def _outcome_reasons(out: dict) -> list:
    codes = []
    for code in out.get("reasons", []) or []:
        if code not in codes:
            codes.append(code)
    for r in out.get("check_reasons", []) or []:
        if r not in codes:
            codes.append(r)
    return codes


def _meets_expectation(out: dict, exp: dict) -> tuple[bool, list]:
    "ZH: 逐条核对场景期望；返回 (是否满足, 不满足项)。 EN: Check scenario expectations one by one; returns (met, failures)."
    fails: list = []
    if "auto" in exp and exp["auto"] is not None and bool(out.get("auto_applicable")) != bool(exp["auto"]):
        fails.append(f"auto_applicable={out.get('auto_applicable')} expected {exp['auto']}")
    if "correct" in exp and exp["correct"] is not None and bool(out.get("correct")) != bool(exp["correct"]):
        fails.append(f"correct={out.get('correct')} expected {exp['correct']}")
    if exp.get("wrong_auto") is not None and int(out.get("wrong_auto_apply", 0)) != int(exp["wrong_auto"]):
        fails.append(f"wrong_auto_apply={out.get('wrong_auto_apply')} expected {exp['wrong_auto']}")
    reasons = _outcome_reasons(out)
    if exp.get("reasons_any"):
        if not any(r in reasons for r in exp["reasons_any"]):
            fails.append(f"none of reasons {exp['reasons_any']} in {reasons}")
    if exp.get("check_reasons_any"):
        cr = list(out.get("check_reasons", []) or [])
        if not any(r in cr for r in exp["check_reasons_any"]):
            fails.append(f"none of check reasons {exp['check_reasons_any']} in {cr}")
    if "check_passed" in exp and exp["check_passed"] is not None:
        if out.get("check_passed") is not exp["check_passed"]:
            fails.append(f"check_passed={out.get('check_passed')} expected {exp['check_passed']}")
    if "mapping_complete" in exp and exp["mapping_complete"] is not None:
        if bool(out.get("mapping_complete")) != bool(exp["mapping_complete"]):
            fails.append(f"mapping_complete={out.get('mapping_complete')} expected {exp['mapping_complete']}")
    if exp.get("merge_status"):
        actual = (out.get("merge_status") or {}).get("horizontal") or (out.get("merge_status") or {}).get("vertical")
        if actual != exp["merge_status"]:
            fails.append(f"merge_status={actual} expected {exp['merge_status']}")
    if "retries" in exp and int(out.get("retries_used", 0)) != int(exp["retries"]):
        fails.append(f"retries_used={out.get('retries_used')} expected {exp['retries']}")
    if exp.get("baseline_ok") is not None and bool(out.get("baseline_ok")) != bool(exp["baseline_ok"]):
        fails.append(f"baseline_ok={out.get('baseline_ok')} expected {exp['baseline_ok']}")
    if exp.get("baseline_reasons_any"):
        br = list(out.get("baseline_reasons", []) or [])
        if not any(r in br for r in exp["baseline_reasons_any"]):
            fails.append(f"none of baseline reasons {exp['baseline_reasons_any']} in {br}")
    if exp.get("baseline_warnings_any"):
        bw = list(out.get("baseline_warnings", []) or [])
        if not any(r in bw for r in exp["baseline_warnings_any"]):
            fails.append(f"none of baseline warnings {exp['baseline_warnings_any']} in {bw}")
    if exp.get("changed_min") is not None:
        ch = out.get("changed") or {}
        if int(ch.get("total", 0)) < int(exp["changed_min"]):
            fails.append(f"changed={ch.get('total')} expected >= {exp['changed_min']}")
    if exp.get("unused_required") is not None and bool(out.get("unused_required")) != bool(exp["unused_required"]):
        fails.append(f"unused_required={out.get('unused_required')} expected {exp['unused_required']}")
    if exp.get("auto_after_unused_confirm") is not None and bool(out.get("auto_after_unused_confirm")) != bool(exp["auto_after_unused_confirm"]):
        fails.append(f"auto_after_unused_confirm={out.get('auto_after_unused_confirm')} expected {exp['auto_after_unused_confirm']}")
    if exp.get("wrong_auto_after_unused_confirm") is not None and int(out.get("wrong_auto_after_unused_confirm", 0)) != int(exp["wrong_auto_after_unused_confirm"]):
        fails.append(f"wrong_auto_after_unused_confirm={out.get('wrong_auto_after_unused_confirm')} expected {exp['wrong_auto_after_unused_confirm']}")
    if exp.get("sensor_size") is not None:
        actual = [out.get("sensor_rows"), out.get("sensor_cols")]
        if actual != list(exp["sensor_size"]):
            fails.append(f"sensor_size={actual} expected {exp['sensor_size']}")
    if exp.get("axis_swap") is not None and bool(out.get("axis_swap")) != bool(exp["axis_swap"]):
        fails.append(f"axis_swap={out.get('axis_swap')} expected {exp['axis_swap']}")
    return (len(fails) == 0), fails


def evaluate_scenario(name: str, seed: int, config: Optional[GestureConfig] = None,
                      collect_details: bool = False) -> dict:
    """ZH: 跑一个场景：基线 -> 训练（必要时补划/合并）-> 候选 -> 独立核对 -> 与真值比较。
    识别器只收到模拟帧，绝不见真值。 EN: Run one scenario: baseline -> training (with
    retry/merge when scheduled) -> candidate -> independent check -> compare with truth.
    The recognizer receives only simulated frames and never sees the truth."""
    spec = _scenario_spec(name, seed)
    cfg = config or DEFAULT_CONFIG
    truth: GestureTruth = spec["truth"]
    sim: GestureSimulator = spec["sim"]
    t_wall0 = time.perf_counter()
    policy_kwargs = dict(spec.get("policy_kwargs") or {})
    policy_obj: Optional[ConnectionPolicy] = (
        build_connection_policy(truth.rows, truth.cols, **policy_kwargs) if policy_kwargs else None)
    rec = SwipeRecognizer(truth.rows, truth.cols, board_key=sim.cfg.board_key,
                          generation=sim.cfg.generation, sid=sim.cfg.sid,
                          direction=sim.cfg.direction, source=sim.cfg.source, config=cfg,
                          policy=policy_obj)
    rec.start()
    baseline_frames = sim.baseline_frames()
    for f in baseline_frames:
        rec.feed_frame(f)
    bs = rec.baseline_status()
    brep = bs.get("report") or {}
    out: dict = {
        "scenario": name, "seed": int(seed), "notes": spec["notes"],
        "rows": truth.rows, "cols": truth.cols, "rotation": spec.get("rotation", 0),
        "truth": truth.mapping(),
        "baseline_ok": bool(bs.get("ok")), "baseline_ready": bool(bs.get("ready")),
        "baseline_frames": int(bs.get("frames", 0)), "baseline_duration_s": _jnum(bs.get("duration_s"), 3),
        "baseline_rate_hz": _jnum(bs.get("rate_hz"), 3),
        "baseline_reasons": [r.get("code") for r in (brep.get("reasons") or [])],
        "baseline_warnings": [w.get("code") for w in (brep.get("warnings") or [])],
        "baseline_over_range_cells": int(brep.get("over_range_cells", 0) or 0),
        "auto_applicable": False, "auto_unconfirmed": False, "correct": False,
        "auto_after_unused_confirm": False, "wrong_auto_after_unused_confirm": 0,
        "unused_required": False, "unused_confirmed": False,
        "sensor_rows": None, "sensor_cols": None,
        "connected_rows": [], "connected_cols": [], "unused_rows": [], "unused_cols": [],
        "unused_rows_truth": list(truth.unused_rows), "unused_cols_truth": list(truth.unused_cols),
        "axis_swap": False,
        "wrong_auto_apply": 0, "check_attempted": False, "check_passed": None,
        "mapping_complete": False, "retries_used": 0, "status": "not_ready",
        "reasons": [], "guidance": [], "check_reasons": [], "check_guidance": [],
        "merge_status": {}, "merge_candidates": {}, "changed": {},
        "contact_seconds": 0.0, "wall_ms": 0.0,
        "counters": {}, "queue": {},
    }
    if spec["baseline_only"]:
        out["status"] = "baseline_only"
        out["reasons"] = list(out["baseline_reasons"])
        out["wall_ms"] = round((time.perf_counter() - t_wall0) * 1000.0, 1)
        out["meets_expectation"], out["expectation_failures"] = _meets_expectation(out, spec["expected"])
        rec.stop("evidence")
        return out
    if not bs.get("ok"):
        out["status"] = "baseline_not_ok"
        out["wall_ms"] = round((time.perf_counter() - t_wall0) * 1000.0, 1)
        out["meets_expectation"], out["expectation_failures"] = _meets_expectation(out, spec["expected"])
        rec.stop("evidence")
        return out

    axis_results: dict = {AXIS_HORIZONTAL: [], AXIS_VERTICAL: []}
    errors: list = []
    contact_seconds = 0.0
    for step in spec["steps"]:
        axis = step["axis"]
        arm = rec.begin_swipe(axis, reverse=bool(step.get("reverse_flag", False)))
        if not arm.get("ok"):
            errors.append({"stage": "begin_swipe", "axis": axis, "detail": arm})
            break
        frames = sim.swipe_frames(step.get("motion", axis), reverse=bool(step.get("motion_reverse", False)),
                                  seconds=step.get("seconds"), path=step.get("path", "straight"))
        for f in frames:
            rec.feed_frame(f)
        result = None
        for ev in rec.drain_events():
            if ev.get("type") == "swipe_complete" and ev.get("axis") == axis:
                result = ev.get("result")
            elif ev.get("type") in ("no_contact", "run_error", "error"):
                errors.append({"stage": "event", "event": ev.get("type"), "detail": str(ev.get("code") or ev.get("reason"))})
        if result is None:
            errors.append({"stage": "no_result", "axis": axis})
            break
        axis_results[axis].append(result)
        contact_seconds += float(result.duration)
    out["retries_used"] = max(0, sum(len(v) for v in axis_results.values()) - 2)
    if len(axis_results[AXIS_HORIZONTAL]) < 1 or len(axis_results[AXIS_VERTICAL]) < 1:
        out["status"] = "error"
        out["errors"] = errors
        out["wall_ms"] = round((time.perf_counter() - t_wall0) * 1000.0, 1)
        out["meets_expectation"], out["expectation_failures"] = _meets_expectation(out, spec["expected"])
        rec.stop("evidence")
        return out
    hres = axis_results[AXIS_HORIZONTAL][0]
    vres = axis_results[AXIS_VERTICAL][0]
    merges: dict = {}
    for axis, results in axis_results.items():
        if len(results) > 1:
            merge = merge_axis_runs(results[0], results[1])
            merges[axis] = merge
    out["merge_status"] = {k: m.status for k, m in merges.items()}
    out["merge_candidates"] = {k: [list(c) for c in m.candidates] for k, m in merges.items()}
    prev = spec.get("previous_mapping")
    confirm = bool(spec.get("confirm_swap", True))
    cand = assemble_candidate(hres, vres, board_rows=truth.rows, board_cols=truth.cols,
                              axis_swap_confirmed=confirm, previous_mapping=prev,
                              horizontal_merge=merges.get(AXIS_HORIZONTAL),
                              vertical_merge=merges.get(AXIS_VERTICAL),
                              baseline_report=brep, config=cfg,
                              policy=policy_obj, unused_confirmed=False)
    cand_unconf = assemble_candidate(hres, vres, board_rows=truth.rows, board_cols=truth.cols,
                                     axis_swap_confirmed=False, previous_mapping=prev,
                                     horizontal_merge=merges.get(AXIS_HORIZONTAL),
                                     vertical_merge=merges.get(AXIS_VERTICAL),
                                     baseline_report=brep, config=cfg,
                                     policy=policy_obj, unused_confirmed=False)
    cand_confirm_unused = candidate_set_unused_confirmed(cand, True)
    check_res: Optional[CheckResult] = None
    if spec.get("check") is not None and cand.training_ok and cand.mapping_complete and not cand.has_conflict:
        arm = rec.begin_check(cand)
        if not arm.get("ok"):
            errors.append({"stage": "begin_check", "detail": arm})
        else:
            check_frames = sim.check_frames(motion=spec["check"].get("motion", "l"),
                                            seconds=spec["check"].get("seconds"))
            for f in check_frames:
                rec.feed_frame(f)
            for ev in rec.drain_events():
                if ev.get("type") == "check_complete":
                    check_res = ev.get("result")
                elif ev.get("type") in ("no_contact", "run_error", "error"):
                    errors.append({"stage": "check_event", "event": ev.get("type")})
            if check_res is not None:
                cand = candidate_set_check(cand, check_res)
                cand_unconf = candidate_set_check(cand_unconf, check_res)
                cand_confirm_unused = candidate_set_check(cand_confirm_unused, check_res)
                contact_seconds += float(check_res.duration)
    cand_confirm_unused = candidate_set_unused_confirmed(cand_confirm_unused, True)
    out["check_attempted"] = check_res is not None
    out["check_passed"] = bool(check_res.passed) if check_res is not None else None
    out["check_reasons"] = [r.get("code") for r in (check_res.reasons if check_res is not None else ())]
    out["check_guidance"] = list(check_res.guidance) if check_res is not None else []
    out["check_details"] = (check_res.to_dict() if (collect_details and check_res is not None) else None)
    out["errors"] = errors
    auto = bool(cand.auto_applicable)
    unconf_auto = bool(cand_unconf.auto_applicable)
    truth_ok = truth.matches(cand)
    confirm_auto = bool(cand_confirm_unused.auto_applicable)
    confirm_correct = truth.matches(cand_confirm_unused)
    out.update({
        "status": cand.status, "confidence": cand.confidence,
        "auto_applicable": auto, "auto_unconfirmed": unconf_auto,
        "auto_after_unused_confirm": confirm_auto,
        "wrong_auto_after_unused_confirm": int(bool(confirm_auto and not confirm_correct)),
        "unused_required": bool(cand.unused_required),
        "unused_confirmed": bool(cand.unused_confirmed),
        "sensor_rows": int(cand.sensor_rows), "sensor_cols": int(cand.sensor_cols),
        "connected_rows": list(cand.connected_rows), "connected_cols": list(cand.connected_cols),
        "unused_rows": list(cand.unused_rows), "unused_cols": list(cand.unused_cols),
        "correct": bool(truth_ok),
        "primary_mapping": {"row_to_sensor": [None if v is None else int(v) for v in cand.row_to_sensor],
                            "col_to_sensor": [None if v is None else int(v) for v in cand.col_to_sensor],
                            "axis_swap": bool(cand.axis_swap)},
        "mapping_complete": bool(cand.mapping_complete),
        "axis_swap": bool(cand.axis_swap), "axis_swap_expected": bool(truth.axis_swap),
        "axis_state": cand.axis_state,
        "reasons": list(cand.reasons), "guidance": list(cand.guidance),
        "changed": dict(cand.changed),
        "candidate_fingerprint": cand.fingerprint(),
        "training_ok": bool(cand.training_ok),
        "wrong_auto_apply": int(bool(auto and not truth_ok)),
        "contact_seconds": round(contact_seconds, 3),
        "wall_ms": round((time.perf_counter() - t_wall0) * 1000.0, 1),
        "counters": dict(rec.counters), "queue": rec.queue.snapshot(),
    })
    if collect_details:
        out["candidate_detail"] = cand.to_dict()
        out["candidate_confirmed_unused_detail"] = cand_confirm_unused.to_dict()
        out["horizontal_detail"] = hres.to_dict()
        out["vertical_detail"] = vres.to_dict()
        out["merge_detail"] = {k: m.to_dict() for k, m in merges.items()}
    out["meets_expectation"], out["expectation_failures"] = _meets_expectation(out, spec["expected"])
    rec.stop("evidence")
    return out


def run_metrics_suite(scenario_names: Optional[Sequence[str]] = None, *, scale_seeds: float = 1.0,
                      config: Optional[GestureConfig] = None, progress: Optional[Callable[[str], None]] = None,
                      examples_per_scenario: int = 3) -> dict:
    """ZH: 运行确定性场景矩阵并汇总：完整排列正确率、拒绝率、错误放行、补划次数、耗时；
    同时收集被拒案例（供 10B_划线识别/rejected_examples.json）。 EN: Run the deterministic
    scenario matrix and aggregate: full-mapping accuracy, rejection rate, wrong auto-apply,
    retry count and durations; also collects rejected examples for evidence."""
    cfg = config or DEFAULT_CONFIG
    names = list(scenario_names or SCENARIO_ORDER)
    scenarios: dict = {}
    rejected_examples: list = []
    totals = {"runs": 0, "correct": 0, "auto": 0, "wrong_auto": 0, "check_attempted": 0,
              "check_passed": 0, "retries": 0, "expectation_failures": 0, "contact_seconds": 0.0,
              "wall_ms": 0.0, "auto_after_unused_confirm": 0,
              "wrong_auto_after_unused_confirm": 0, "unused_required_runs": 0}
    t_all = time.perf_counter()
    for name in names:
        base_seeds = SCENARIO_SEEDS.get(name, 30)
        n = max(1, int(round(base_seeds * scale_seeds)))
        rows = []
        for seed in range(n):
            res = evaluate_scenario(name, seed, config=cfg, collect_details=False)
            rows.append(res)
            totals["runs"] += 1
            totals["correct"] += int(bool(res.get("correct")))
            totals["auto"] += int(bool(res.get("auto_applicable")))
            totals["wrong_auto"] += int(res.get("wrong_auto_apply", 0))
            totals["auto_after_unused_confirm"] += int(bool(res.get("auto_after_unused_confirm")))
            totals["wrong_auto_after_unused_confirm"] += int(res.get("wrong_auto_after_unused_confirm", 0))
            totals["unused_required_runs"] += int(bool(res.get("unused_required")))
            totals["check_attempted"] += int(bool(res.get("check_attempted")))
            totals["check_passed"] += int(bool(res.get("check_passed")))
            totals["retries"] += int(res.get("retries_used", 0))
            totals["expectation_failures"] += int(not res.get("meets_expectation", False))
            totals["contact_seconds"] += float(res.get("contact_seconds", 0.0) or 0.0)
            totals["wall_ms"] += float(res.get("wall_ms", 0.0) or 0.0)
            if (not res.get("auto_applicable") or not res.get("correct")) and len(rejected_examples) < 140:
                if sum(1 for e in rejected_examples if e.get("scenario") == name) < examples_per_scenario:
                    rejected_examples.append({
                        "scenario": name, "seed": seed, "status": res.get("status"),
                        "auto_applicable": res.get("auto_applicable"), "correct": res.get("correct"),
                        "auto_after_unused_confirm": res.get("auto_after_unused_confirm"),
                        "unused_required": res.get("unused_required"),
                        "unused_rows": res.get("unused_rows"), "unused_cols": res.get("unused_cols"),
                        "mapping_complete": res.get("mapping_complete"),
                        "reasons": res.get("reasons"), "check_reasons": res.get("check_reasons"),
                        "guidance": res.get("guidance"), "check_guidance": res.get("check_guidance"),
                        "baseline_reasons": res.get("baseline_reasons"),
                        "mapping": res.get("primary_mapping"), "truth": res.get("truth"),
                        "notes": res.get("notes"),
                    })
        spec = _scenario_spec(name, 0)
        runs = len(rows)
        correct = sum(1 for r in rows if r.get("correct"))
        auto = sum(1 for r in rows if r.get("auto_applicable"))
        wrong_auto = sum(int(r.get("wrong_auto_apply", 0)) for r in rows)
        confirm_auto = sum(1 for r in rows if r.get("auto_after_unused_confirm"))
        wrong_confirm_auto = sum(int(r.get("wrong_auto_after_unused_confirm", 0)) for r in rows)
        unused_required_n = sum(1 for r in rows if r.get("unused_required"))
        check_att = sum(1 for r in rows if r.get("check_attempted"))
        check_pass = sum(1 for r in rows if r.get("check_passed"))
        retries = sum(int(r.get("retries_used", 0)) for r in rows)
        status_counts: dict = {}
        reason_hist: dict = {}
        guidance_hist: dict = {}
        check_reason_hist: dict = {}
        baseline_reason_hist: dict = {}
        axis_swap_count = sum(1 for r in rows if r.get("axis_swap"))
        auto_unconf = sum(1 for r in rows if r.get("auto_unconfirmed"))
        for r in rows:
            st = str(r.get("status"))
            status_counts[st] = status_counts.get(st, 0) + 1
            for code in (r.get("reasons") or []):
                reason_hist[code] = reason_hist.get(code, 0) + 1
            for code in (r.get("check_reasons") or []):
                check_reason_hist[code] = check_reason_hist.get(code, 0) + 1
            for code in (r.get("guidance") or []):
                guidance_hist[code] = guidance_hist.get(code, 0) + 1
            for code in (r.get("baseline_reasons") or []):
                baseline_reason_hist[code] = baseline_reason_hist.get(code, 0) + 1
        failed_expected = [{"seed": r.get("seed"), "failures": r.get("expectation_failures")}
                           for r in rows if not r.get("meets_expectation", False)]
        scenarios[name] = {
            "notes": spec["notes"], "scenario": {"rows": spec["spec"]["rows"], "cols": spec["spec"]["cols"],
                                                "rate_hz": spec["spec"]["rate_hz"], "sim": _jsonable(spec["spec"]["sim"]),
                                                "steps": spec["steps"], "check": spec["check"],
                                                "policy": _jsonable(spec.get("policy_kwargs") or {})},
            "expected": spec["expected"], "runs": runs,
            "correct": correct, "correct_rate": round(correct / max(1, runs), 4),
            "auto_applicable": auto, "auto_apply_rate": round(auto / max(1, runs), 4),
            "rejected": runs - auto, "rejection_rate": round((runs - auto) / max(1, runs), 4),
            "wrong_auto_apply": wrong_auto,
            "unused_required_runs": unused_required_n,
            "auto_after_unused_confirm": confirm_auto,
            "wrong_auto_after_unused_confirm": wrong_confirm_auto,
            "check_attempted": check_att, "check_passed": check_pass,
            "check_pass_rate": round(check_pass / max(1, check_att), 4) if check_att else None,
            "retries_total": retries, "retries_avg": round(retries / max(1, runs), 3),
            "axis_swap_candidates": axis_swap_count, "auto_applicable_unconfirmed": auto_unconf,
            "status_counts": status_counts, "reason_histogram": reason_hist,
            "check_reason_histogram": check_reason_hist, "guidance_histogram": guidance_hist,
            "baseline_reason_histogram": baseline_reason_hist,
            "contact_seconds_avg": round(sum(float(r.get("contact_seconds", 0.0) or 0.0) for r in rows) / max(1, runs), 3),
            "wall_ms_avg": round(sum(float(r.get("wall_ms", 0.0) or 0.0) for r in rows) / max(1, runs), 1),
            "all_meet_expectation": not failed_expected,
            "expectation_failures": failed_expected[:8],
        }
        if progress:
            progress(f"{name}: runs={runs} correct={correct} auto={auto} wrong_auto={wrong_auto} "
                     f"auto_confirm={confirm_auto} check={check_pass}/{check_att} meet={not failed_expected} "
                     f"wall={scenarios[name]['wall_ms_avg']}ms avg")
    wall = time.perf_counter() - t_all
    summary = {
        "runs": totals["runs"], "correct": totals["correct"],
        "correct_rate": round(totals["correct"] / max(1, totals["runs"]), 4),
        "auto_applicable": totals["auto"], "auto_apply_rate": round(totals["auto"] / max(1, totals["runs"]), 4),
        "rejected": totals["runs"] - totals["auto"], "rejection_rate": round((totals["runs"] - totals["auto"]) / max(1, totals["runs"]), 4),
        "wrong_auto_apply": totals["wrong_auto"],
        "unused_required_runs": totals["unused_required_runs"],
        "auto_after_unused_confirm": totals["auto_after_unused_confirm"],
        "wrong_auto_after_unused_confirm": totals["wrong_auto_after_unused_confirm"],
        "check_attempted": totals["check_attempted"], "check_passed": totals["check_passed"],
        "retries_total": totals["retries"],
        "expectation_failures": totals["expectation_failures"],
        "contact_seconds_total": round(totals["contact_seconds"], 2),
        "wall_seconds": round(wall, 2),
    }
    return {
        "schema": "arrayreader.wiring_gesture.metrics.v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {"python": __import__("sys").version.split()[0], "numpy": np.__version__,
                        "r16_codes": int(r16.MAX_CODE + 1), "simulation_only": True},
        "config": {k: _jsonable(v) for k, v in cfg.__dict__.items()},
        "seed_policy": {"base_seeds": SCENARIO_SEEDS, "scale_seeds": scale_seeds,
                        "deterministic": "scenario+seed -> numpy PCG64 streams; recognizer sees only frames"},
        "summary": summary, "scenarios": scenarios, "rejected_examples": rejected_examples,
        "reference_targets": _reference_targets(scenarios, summary),
        "notes": [
            "All results are simulation-only; no real touch panel, real board or real user actions were tested.",
            "The simulator is a simplified model: separable Gaussian contact, conductance addition, random channel gains, crosstalk blur, R16 quantization; it is not a validated contact-physics model.",
            "Thresholds are initial empirical values from 10B requirements and these simplified trials, not product calibration parameters.",
            "correct = candidate equals truth exactly (axis, dimensions, both permutations) for its primary mapping; wrong_auto_apply = auto_applicable and not correct.",
            "rejected = not auto_applicable (includes review / missing / rejected / baseline-blocked).",
            "retries_total counts extra training swipes beyond the two standard swipes.",
            "Small-array scenarios: auto_applicable is before confirming unused channels; auto_after_unused_confirm is after the user explicitly confirms the unused sets (and the mapping equals truth exactly, including board raw size, sensor size and unused channels).",
            "candidate never infers absolute FPC pin numbers; only relative order in the user-agreed top-left frame.",
        ],
    }


def _reference_targets(scenarios: dict, summary: dict) -> list:
    "ZH: 与 10B 参考目标逐条对照（如实记录实际值，未达成时写明）。 EN: Compare each 10B reference target with actual values (honest; states gaps)."
    def sc(name):
        return scenarios.get(name, {})
    t1 = sc("ref_12x12_100hz_2s")
    t2 = sc("ref_32x32_10hz_2s")
    t3 = sc("ref_32x32_10hz_13s")
    t4 = sc("ref_12x12_missing_column")
    s_known = sc("small_9x9_known_12x12")
    s_unknown = sc("small_9x9_unknown_12x12")
    s_missing = sc("small_9x9_unknown_missing_col")
    s_ghost = sc("small_9x9_unknown_extra_ghost")
    s_swap = sc("small_9x9_axis_swap_12x12")
    return [
        {"target": "12x12 @100Hz, 2s each: full arrangement correct 30/30",
         "actual": f"correct {t1.get('correct')}/{t1.get('runs')}, auto {t1.get('auto_applicable')}/{t1.get('runs')}, wrong_auto {t1.get('wrong_auto_apply')}",
         "met": bool(t1 and t1.get("correct") == t1.get("runs") and t1.get("wrong_auto_apply") == 0)},
        {"target": "32x32 @10Hz, 2s each: spacing rejection 30/30 (or document low correct)",
         "actual": f"auto {t2.get('auto_applicable')}/{t2.get('runs')} (rejected {t2.get('rejected')}/{t2.get('runs')}), correct {t2.get('correct')}/{t2.get('runs')}, reasons {t2.get('reason_histogram')}",
         "met": bool(t2 and t2.get("auto_applicable") == 0 and t2.get("wrong_auto_apply") == 0)},
        {"target": "32x32 @10Hz, 13s each: full correct 30/30",
         "actual": f"correct {t3.get('correct')}/{t3.get('runs')}, auto {t3.get('auto_applicable')}/{t3.get('runs')}, wrong_auto {t3.get('wrong_auto_apply')}",
         "met": bool(t3 and t3.get("correct") == t3.get("runs") and t3.get("wrong_auto_apply") == 0)},
        {"target": "12x12 missing one column: rejected 30/30",
         "actual": f"auto {t4.get('auto_applicable')}/{t4.get('runs')} (rejected {t4.get('rejected')}/{t4.get('runs')}), reasons {t4.get('reason_histogram')}, wrong_auto {t4.get('wrong_auto_apply')}",
         "met": bool(t4 and t4.get("auto_applicable") == 0 and t4.get("wrong_auto_apply") == 0)},
        {"target": "No wrong auto-apply across the whole deterministic suite",
         "actual": f"wrong_auto_apply={summary.get('wrong_auto_apply')} over {summary.get('runs')} runs",
         "met": bool(summary.get("wrong_auto_apply") == 0)},
        {"target": "Small array 9x9 on 12x12 (known sets / unknown target+unused confirmation) correct and auto after confirmation",
         "actual": f"known correct {s_known.get('correct')}/{s_known.get('runs')} auto {s_known.get('auto_applicable')}/{s_known.get('runs')}; unknown correct {s_unknown.get('correct')}/{s_unknown.get('runs')} auto-before-confirm {s_unknown.get('auto_applicable')}/{s_unknown.get('runs')} auto-after-confirm {s_unknown.get('auto_after_unused_confirm')}/{s_unknown.get('runs')}",
         "met": bool(s_known and s_unknown and s_known.get("correct") == s_known.get("runs")
                     and s_known.get("auto_applicable") == s_known.get("runs")
                     and s_unknown.get("correct") == s_unknown.get("runs")
                     and s_unknown.get("auto_applicable") == 0
                     and s_unknown.get("auto_after_unused_confirm") == s_unknown.get("runs")
                     and s_unknown.get("wrong_auto_after_unused_confirm") == 0)},
        {"target": "Small array missing connected column / ghost on unused channel: explicitly blocked, never silently chosen",
         "actual": f"missing: auto {s_missing.get('auto_applicable')}/{s_missing.get('runs')}, reasons {s_missing.get('reason_histogram')}; ghost: auto {s_ghost.get('auto_applicable')}/{s_ghost.get('runs')}, reasons {s_ghost.get('reason_histogram')}",
         "met": bool(s_missing and s_ghost and s_missing.get("auto_applicable") == 0 and s_ghost.get("auto_applicable") == 0
                     and s_missing.get("wrong_auto_after_unused_confirm") == 0 and s_ghost.get("wrong_auto_after_unused_confirm") == 0)},
        {"target": "Small array axis swap candidate correct + requires unused/swap confirmation",
         "actual": f"correct {s_swap.get('correct')}/{s_swap.get('runs')}, auto-before-confirm {s_swap.get('auto_applicable')}/{s_swap.get('runs')}, auto-after-confirm {s_swap.get('auto_after_unused_confirm')}/{s_swap.get('runs')}",
         "met": bool(s_swap and s_swap.get("correct") == s_swap.get("runs")
                     and s_swap.get("auto_applicable") == 0
                     and s_swap.get("wrong_auto_after_unused_confirm") == 0)},
        {"target": "No wrong auto-apply after unused confirmation across the whole suite",
         "actual": f"wrong_auto_after_unused_confirm={summary.get('wrong_auto_after_unused_confirm')} over {summary.get('runs')} runs",
         "met": bool(summary.get("wrong_auto_after_unused_confirm") == 0)},
    ]


# === APPEND MARKER ===
