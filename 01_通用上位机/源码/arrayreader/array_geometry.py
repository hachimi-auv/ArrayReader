"""ZH: 大板接小阵列的几何适配与只读诊断服务（纯 Python/NumPy，无 Qt、无引擎命令）。
本模块把 12×12 板端原始码矩阵映射为 9×9 等传感器逻辑矩阵，保留 306 B 原始帧与 INFO/协议不变；
区分“物理未接 unused”“逻辑坏点/坏线 bad（保留坐标与质量）”和“显示/导出裁剪 view crop（隐藏线仍在网络内）”。
提供校验、快照/恢复、板端只读诊断、手势实际跨线数、csv_export 兼容映射快照，以及接线候选/映射的惰性适配。

EN: Geometry adapter and read-only diagnostic service for a large board driving a small array
(pure Python/NumPy, no Qt, no engine commands).  Maps raw 12x12 board code matrices onto 9x9 etc.
sensor logical matrices while preserving 306 B raw frames and INFO/protocol; distinguishes
physically unused channels, logical bad points/lines (kept with coordinates and quality) and view/export
crops (hidden lines remain part of the network).  Provides validation, snapshot/restore, read-only board
diagnostics, actual crossed-line counts for gesture guidance, csv_export-compatible mapping snapshots,
and lazy adapters for wiring candidates/maps.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, Sequence

import numpy as np

from . import r16

GEOMETRY_SCHEMA = "arrayreader.array_geometry.v1"
VIEW_SCHEMA = "arrayreader.sensor_view.v1"
MAPPING_VERSION = 1
COORDINATE_SYSTEM_SENSOR = "sensor"
COORDINATE_SYSTEM_BOARD = "board_raw"
KNOWN_INPUT_SCHEMAS = (
    GEOMETRY_SCHEMA,
    "arrayreader.wiring.snapshot.v1",
    "arrayreader.wiring_gesture.candidate.v1",
    "arrayreader.export.mapping/1",
)
# ZH: 稳定状态/质量字符串（不随界面语言变化）。 EN: Stable state/quality strings (never translated).
STATE_MAPPED = "mapped"
STATE_UNUSED = "unused"
STATE_UNDETERMINED = "undetermined"
CELL_USED_OK = "used_ok"
CELL_USED_BAD = "used_bad"
CELL_UNUSED = "unused"
CELL_UNUSED_ACTIVE = "unused_active"
VIEW_VISIBLE = "visible"
VIEW_HIDDEN = "hidden"
# ZH: 12×12 L1 的 FPC 电气脚号表（仅适用于已核对的 V1-mini 硬件；来自 10_A 需求文档，不靠猜测）。
# EN: FPC electrical pin tables for the 12x12 L1 (verified V1-mini hardware only; from requirement 10_A, never guessed).
L1_FPC_PIN_TABLE = {
    "rows": (5, 8, 7, 6, 1, 3, 4, 2, 10, 12, 11, 9),
    "cols": (5, 8, 7, 6, 11, 12, 10, 9, 1, 3, 4, 2),
}
# ZH: 导出共同列（与 csv_export.FRAME_KEYS 一致；用于列数核算，不在此处写 CSV）。
# EN: Common export columns (same as csv_export.FRAME_KEYS; used for column-count accounting only).
COMMON_EXPORT_COLUMNS = ("frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc")
UNUSED_SEMANTICS = {
    "unused_is_confirmed_unconnected": True,
    "crop_is_not_unused": True,
    "bad_point_is_not_unused": True,
    "unused_never_indexed": True,
    "unused_excluded_from_logical_stats": True,
    "unused_columns_are_not_bad_points": True,
}
# ZH: 失败代码优先级：主错误码取列表中最先出现的，其余全部保留在 issues 里。
# EN: Failure code priority: primary code is the first present in this list; all issues remain in issues.
_CODE_PRIORITY = (
    "invalid_schema", "board_geometry_unknown", "board_geometry_mismatch", "board_role_mismatch",
    "invalid_mapping_length", "capacity_exceeded_rows", "capacity_exceeded_cols", "axis_swap_unconfirmed",
    "sensor_size_mismatch", "duplicate_sensor_line", "board_role_change", "sensor_line_out_of_range",
    "board_channel_out_of_range", "invalid_mapping_value", "mapping_direction_conflict",
    "unused_channel_mapped", "undetermined_channel", "missing_sensor_line", "state_conflict",
    "channel_list_invalid", "unused_list_mismatch", "mapping_incomplete",
)


def _issue(code: str, message: str, *, correction: str = "", **details) -> dict:
    """ZH: 构造稳定问题条目（code/message/correction/details）。 EN: Build a stable issue entry (code/message/correction/details)."""
    out = {"code": str(code), "message": str(message), "correction": str(correction)}
    if details:
        out["details"] = dict(details)
    return out


class GeometryError(ValueError):
    """ZH: 几何校验/恢复失败；`.code` 为稳定 ASCII 代码，`.issues` 含全部问题与纠正建议。
    EN: Geometry validation/restore failure; `.code` is a stable ASCII code and `.issues` holds all problems and corrections."""

    def __init__(self, code: str, message: str = "", issues: Optional[list] = None, details: Optional[dict] = None,
                 correction: str = ""):
        self.code = str(code or "geometry_error")
        self.issues = list(issues or [])
        self.details = dict(details or {})
        if not self.issues:
            self.issues = [_issue(self.code, message or self.code, correction=correction)]
        super().__init__(message or self.code)

    def as_dict(self) -> dict:
        """ZH: JSON 安全错误表示（含全部问题）。 EN: JSON-safe error representation including every issue."""
        return {"code": self.code, "message": str(self), "issues": list(self.issues), "details": dict(self.details)}


def _int_or_none(value) -> Optional[int]:
    """ZH: 严格整数转换（排除 bool、非整数浮点、NaN、无效文本）。 EN: Strict integer conversion (rejects bool, non-integral float, NaN, bad text)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if text and (text.isdigit() or (text[0] in "+-" and text[1:].isdigit())):
            try:
                return int(text)
            except Exception:
                return None
    return None


def _pick_int(*values) -> Optional[int]:
    """ZH: 返回第一个可严格转换为整数的值。 EN: Return the first value strictly convertible to int."""
    for value in values:
        iv = _int_or_none(value)
        if iv is not None:
            return iv
    return None


def _looks_like_mapping_doc(doc) -> bool:
    """ZH: 判断字典是否像映射快照（含一基/零基排列、通道表或映射完整性）。 EN: Whether a dict looks like a mapping snapshot (1-based/0-based arrays, channels or completeness flag)."""
    if not isinstance(doc, Mapping):
        return False
    keys = ("row_to_sensor", "col_to_sensor", "row_to_sensor0", "col_to_sensor0",
            "sensor_row_to_board", "sensor_col_to_board", "sensor_row_to_board0",
            "sensor_col_to_board0", "channels", "mapping_complete", "axis_swap")
    return any(k in doc for k in keys)


def _coerce_spec(spec) -> dict:
    """ZH: 把 dict / ArrayGeometry / WiringCandidate / WiringMap 等统一为 JSON 安全字典；优先用对象自身 snapshot()/to_dict()/mapping_dict()，保证 1 基快照语义。
    EN: Normalise dict / ArrayGeometry / WiringCandidate / WiringMap etc. into a JSON-safe dict; prefer the object's own snapshot()/to_dict()/mapping_dict() so 1-based snapshot semantics apply."""
    if isinstance(spec, ArrayGeometry):
        return spec.to_snapshot()
    if isinstance(spec, Mapping):
        doc = dict(spec)
    else:
        doc = None
        for attr in ("snapshot", "to_dict", "mapping_dict"):
            fn = getattr(spec, attr, None)
            if callable(fn):
                try:
                    value = fn()
                except Exception as exc:
                    raise GeometryError("invalid_schema", f"adapter {attr}() failed: {type(exc).__name__}: {exc}")
                if isinstance(value, Mapping):
                    doc = dict(value)
                    break
        if doc is None:
            raise GeometryError("invalid_schema", "geometry spec must be a dict or provide snapshot()/to_dict()/mapping_dict()")
    nested = doc.get("mapping")
    if isinstance(nested, Mapping) and _looks_like_mapping_doc(nested):
        merged = dict(doc)
        for key, value in dict(nested).items():
            merged.setdefault(key, value)
        merged.pop("mapping", None)
        doc = merged
    return doc


def _entry_state(text) -> Optional[str]:
    """ZH: 把状态文本归一化为 mapped/unused/undetermined；未知返回 None。 EN: Normalise a state text to mapped/unused/undetermined; unknown returns None."""
    if text is None:
        return None
    t = str(text).strip().lower().replace("-", "_").replace(" ", "_")
    if t in ("mapped", "used", "confirmed", "connected", "applied", "ok", "active", "true"):
        return STATE_MAPPED
    if t in ("unused", "confirmed_unused", "unconnected", "not_connected", "none", "empty", "unassigned", "false"):
        return STATE_UNUSED
    if t in ("undetermined", "unknown", "unset", "unconfirmed", "pending", "undecided", "not_determined", "?"):
        return STATE_UNDETERMINED
    return None


def _parse_mapping_entry(value, *, zero_based: bool):
    """ZH: 解析单个映射项为 (一基整数或 None, 状态提示 None/unused/undetermined/invalid)。 EN: Parse one mapping entry into (1-based int or None, state hint None/unused/undetermined/invalid)."""
    if value is None:
        return None, None
    if isinstance(value, str):
        text = value.strip().lower()
        hint = _entry_state(text)
        if hint in (STATE_UNUSED, STATE_UNDETERMINED):
            return None, hint
        if text in ("", "null", "none"):
            return None, None
        iv = _int_or_none(text)
        if iv is None:
            return None, "invalid"
    else:
        iv = _int_or_none(value)
        if iv is None:
            return None, "invalid"
    if iv == -1:
        return None, STATE_UNDETERMINED
    if zero_based:
        iv += 1
    return iv, None


def _norm_channel_list(value, dim: int, *, zero_based: bool = False):
    """ZH: 归一化板端通道列表为一基排序列表；None 表示未声明，非法抛 ValueError。 EN: Normalise a board-channel list into sorted 1-based ints; None means absent, invalid raises ValueError."""
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise ValueError("channel list is not a list")
    out = []
    for item in value:
        iv = _int_or_none(item)
        if iv is None:
            raise ValueError(f"channel list item {item!r} is not an integer")
        if zero_based:
            iv += 1
        if not (1 <= iv <= dim):
            raise ValueError(f"channel {iv} outside 1..{dim}")
        out.append(iv)
    return sorted(set(out))


def _normalize_state_map(value, dim: int, axis: str, issues: list):
    """ZH: 解析 row_state/col_state（字典或列表）为通道状态集合；返回 (unused_set, undetermined_set)。 EN: Parse row_state/col_state (dict or list) into channel-state sets; returns (unused_set, undetermined_set)."""
    unused: set = set()
    undet: set = set()
    if value is None:
        return unused, undet
    if isinstance(value, Mapping):
        for key, raw_state in value.items():
            key_text = str(key).strip().lower()
            if key_text.startswith(("row:", "col:")):
                if not key_text.startswith(axis + ":"):
                    continue
                key_text = key_text.split(":", 1)[1]
            ch = _int_or_none(key_text)
            if ch is None or not (1 <= ch <= dim):
                issues.append(_issue("channel_list_invalid", f"{axis}_state channel {key!r} outside 1..{dim}"))
                continue
            hint = _entry_state(raw_state)
            if hint == STATE_UNUSED:
                unused.add(ch)
            elif hint == STATE_UNDETERMINED:
                undet.add(ch)
    elif isinstance(value, (list, tuple)):
        if len(value) != dim:
            issues.append(_issue("channel_list_invalid", f"{axis}_state length {len(value)} != {dim}"))
        for i, raw_state in enumerate(value[:dim]):
            hint = _entry_state(raw_state)
            if hint == STATE_UNUSED:
                unused.add(i + 1)
            elif hint == STATE_UNDETERMINED:
                undet.add(i + 1)
    return unused, undet


def _parse_channels(raw, board_rows: int, board_cols: int, issues: list):
    """ZH: 解析 channels 通道表为每轴 {board: (target|None, state)}；兼容 WiringCandidate/接线表/映射快照。 EN: Parse a channels table into per-axis {board: (target|None, state)} maps; accepts wiring candidate/editor/snapshot shapes."""
    out = {"row": {}, "col": {}}
    if not isinstance(raw, (list, tuple)):
        return out
    row_state_words = ("row", "rows", "r", "行", "drive", "driver")
    col_state_words = ("col", "cols", "c", "列", "receive", "receiver", "sense")
    for idx, entry in enumerate(raw):
        if not isinstance(entry, Mapping):
            continue
        group = str(entry.get("group") or entry.get("axis") or entry.get("kind") or entry.get("type") or "").strip().lower()
        if group in row_state_words:
            axis, dim = "row", board_rows
        elif group in col_state_words:
            axis, dim = "col", board_cols
        else:
            issues.append(_issue("channel_list_invalid", f"channel[{idx}] has unknown group {group!r}"))
            continue
        board = _pick_int(entry.get("board"), entry.get("channel"), entry.get("board_channel"), entry.get("board_index"), entry.get("line"))
        if board is None and "board0" in entry:
            b0 = _int_or_none(entry.get("board0"))
            board = b0 + 1 if b0 is not None else None
        if board is None or not (1 <= board <= dim):
            issues.append(_issue("channel_list_invalid", f"channel[{idx}] {axis} board index out of range 1..{dim}", board=board))
            continue
        target = _pick_int(entry.get("target"), entry.get("sensor"), entry.get("sensor_line"), entry.get("sensor_index"), entry.get("to"))
        if target is None and "target0" in entry:
            t0 = _int_or_none(entry.get("target0"))
            target = t0 + 1 if t0 is not None else None
        state = _entry_state(entry.get("state") if "state" in entry else entry.get("status"))
        if state is None:
            if target is None:
                state = STATE_UNUSED if any(k in entry for k in ("state", "status")) else STATE_UNDETERMINED
            else:
                state = STATE_MAPPED
        if state == STATE_MAPPED and target is None:
            state = STATE_UNDETERMINED
        if state != STATE_MAPPED:
            target = None
        existing = out[axis].get(board)
        if existing is not None and existing != (target, state):
            issues.append(_issue("mapping_direction_conflict", f"channel[{idx}] repeats {axis} board {board} with a different target/state"))
        out[axis][board] = (target, state)
    return out


def _board_signature_from_info(info) -> dict:
    """ZH: 从 INFO 提取板卡身份/几何签名（仅用已有字段；不推断 FPC 脚号）。 EN: Extract a board identity/geometry signature from INFO (existing fields only; never infers FPC pins)."""
    if info is None:
        return {}
    sig = {"rows": _int_or_none(getattr(info, "rows", None)), "cols": _int_or_none(getattr(info, "cols", None)),
           "model": _int_or_none(getattr(info, "model", None)), "map_id": _int_or_none(getattr(info, "map_id", None))}
    uid = getattr(info, "uid_hex", None)
    if uid:
        sig["uid_hex"] = str(uid).upper()
    hw = getattr(info, "hw_revision", None)
    if hw:
        sig["hw_revision"] = str(hw)
    bidir = getattr(info, "bidir", None)
    if bidir is not None:
        sig["profile_id"] = _int_or_none(getattr(bidir, "profile_id", None))
        sig["profile_rev"] = _int_or_none(getattr(bidir, "profile_rev", None))
        rp = getattr(bidir, "rows_pins", None)
        cp = getattr(bidir, "cols_pins", None)
        if rp is not None:
            sig["rows_pins"] = [int(v) for v in rp]
        if cp is not None:
            sig["cols_pins"] = [int(v) for v in cp]
    if _int_or_none(getattr(info, "model", None)) == 1:
        sig["board_id"] = "L1"
    elif _int_or_none(getattr(info, "model", None)) == 0xFF01:
        sig["board_id"] = "SIM"
    return sig


def _normalize_board_meta(doc: Mapping, spec_board: Mapping, info) -> dict:
    """ZH: 归一化板卡签名（只保留稳定字段；info 只补缺失值，不覆盖已声明冲突值）。 EN: Normalise the board signature (stable fields only; info only fills gaps and never overwrites declared values)."""
    out: dict = {}
    sig = _board_signature_from_info(info)
    def _take(*values):
        for v in values:
            if v is not None and v != "":
                return v
        return None
    model = _pick_int(doc.get("model"), spec_board.get("model"), sig.get("model"))
    if model is not None:
        out["model"] = model
    map_id = _pick_int(doc.get("map_id"), spec_board.get("map_id"), sig.get("map_id"))
    if map_id is not None:
        out["map_id"] = map_id
    rows = _pick_int(spec_board.get("rows"), sig.get("rows"))
    cols = _pick_int(spec_board.get("cols"), sig.get("cols"))
    if rows is not None:
        out["rows"] = rows
    if cols is not None:
        out["cols"] = cols
    board_id = _take(doc.get("board_id"), spec_board.get("board_id"), sig.get("board_id"))
    if board_id:
        out["board_id"] = str(board_id)
    uid = _take(doc.get("uid_hex"), spec_board.get("uid_hex"), spec_board.get("uid"), sig.get("uid_hex"))
    if isinstance(uid, (bytes, bytearray)):
        uid = bytes(uid).hex().upper()
    if uid:
        out["uid_hex"] = str(uid).upper()
    hw = _take(doc.get("hw_revision"), spec_board.get("hw_revision"), spec_board.get("revision"), sig.get("hw_revision"))
    if hw:
        out["hw_revision"] = str(hw)
    for key in ("profile_id", "profile_rev"):
        val = _pick_int(spec_board.get(key), sig.get(key))
        if val is not None:
            out[key] = val
    for key in ("rows_pins", "cols_pins"):
        val = spec_board.get(key) if isinstance(spec_board, Mapping) else None
        if val is None and sig.get(key) is not None:
            val = sig.get(key)
        if isinstance(val, (list, tuple)):
            out[key] = [int(v) for v in val]
    return out

def _parse_board_array(raw, board_len: int, zero_based: bool, axis: str, issues: list):
    """ZH: 解析板端→传感器数组（长度=板端通道数）；返回 (值列表, 未接提示集合, 不确定提示集合)。 EN: Parse a board-to-sensor array (length = board channels); returns (values, unused hints, undetermined hints)."""
    vals = [None] * board_len
    hint_unused: set = set()
    hint_undet: set = set()
    if raw is None:
        return vals, hint_unused, hint_undet
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        issues.append(_issue("invalid_mapping_length", f"{axis}_to_sensor is not a list", axis=axis))
        return vals, hint_unused, hint_undet
    if len(raw) != board_len:
        issues.append(_issue("invalid_mapping_length",
                             f"{axis}_to_sensor length {len(raw)} != board {axis} channels {board_len}",
                             correction=f"provide exactly {board_len} entries for board {axis} channels",
                             axis=axis, length=len(raw), expected=board_len))
    for i in range(board_len):
        entry = raw[i] if i < len(raw) else None
        value, hint = _parse_mapping_entry(entry, zero_based=zero_based)
        ch = i + 1
        if hint == "invalid":
            issues.append(_issue("invalid_mapping_value", f"{axis}_to_sensor[{ch}] value {entry!r} is not a sensor line or state",
                                 axis=axis, channel=ch))
            continue
        if hint == STATE_UNUSED:
            hint_unused.add(ch)
        elif hint == STATE_UNDETERMINED:
            hint_undet.add(ch)
        elif value is not None:
            vals[i] = value
    return vals, hint_unused, hint_undet


def _parse_sensor_array(raw, axis_label: str, board_cap: int, target_len: Optional[int], zero_based: bool, issues: list):
    """ZH: 解析传感器→板端数组（长度=传感器该轴根数）；返回 (板端通道值列表, 不确定传感器线集合)。 EN: Parse a sensor-to-board array (length = sensor lines on that axis); returns (board channel values, undetermined sensor lines)."""
    out: list = []
    undet_lines: set = set()
    if raw is None:
        raw_list = []
    elif isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        issues.append(_issue("invalid_mapping_length", f"{axis_label} is not a list", axis=axis_label))
        raw_list = []
    else:
        raw_list = list(raw)
    if target_len is not None and len(raw_list) != target_len:
        issues.append(_issue("invalid_mapping_length",
                             f"{axis_label} length {len(raw_list)} != sensor line count {target_len}",
                             correction="list one board channel for every sensor line on this axis",
                             axis=axis_label, length=len(raw_list), expected=target_len))
    count = target_len if target_len is not None else len(raw_list)
    seen_channels: dict = {}
    for i in range(max(0, count)):
        entry = raw_list[i] if i < len(raw_list) else None
        value, hint = _parse_mapping_entry(entry, zero_based=zero_based)
        line = i + 1
        if hint == "invalid":
            issues.append(_issue("invalid_mapping_value", f"{axis_label}[{line}] value {entry!r} is not a board channel or state",
                                 axis=axis_label, sensor_line=line))
            out.append(None)
            continue
        if hint in (STATE_UNDETERMINED, STATE_UNUSED):
            undet_lines.add(line)
            out.append(None)
            continue
        if value is None:
            out.append(None)
            continue
        if not (1 <= value <= board_cap):
            issues.append(_issue("board_channel_out_of_range",
                                 f"{axis_label}[{line}] board channel {value} outside 1..{board_cap}",
                                 correction="check that sensor lines only map to board channels of the matching axis; whole-axis swap must be explicit",
                                 axis=axis_label, sensor_line=line, channel=value, capacity=board_cap))
            out.append(None)
            continue
        if value in seen_channels:
            issues.append(_issue("duplicate_sensor_line",
                                 f"{axis_label}: board channel {value} is mapped from both sensor line {seen_channels[value]} and sensor line {line}",
                                 correction="each board channel serves exactly one sensor line; keep one mapping and confirm unused or remap the other",
                                 axis=axis_label, board_channel=value, sensor_lines=[seen_channels[value], line]))
        else:
            seen_channels[value] = line
        out.append(value)
    return out, undet_lines


def _classify_axis(axis: str, vals: list, target_count: int, hint_unused: set, hint_undet: set,
                   explicit_unused: Optional[list], explicit_undet: Optional[list],
                   state_unused: set, state_undet: set, claimed_incomplete: bool, issues: list):
    """ZH: 区分每个板端通道的 mapped / 已确认 unused / 未确定，并记录冲突；返回 (used_map, unused_set, undet_set)。 EN: Classify each board channel as mapped / confirmed unused / undetermined and record conflicts; returns (used_map, unused_set, undet_set)."""
    used_map = {i + 1: v for i, v in enumerate(vals) if isinstance(v, int)}
    explicit_present = explicit_unused is not None
    unused_all = set(hint_unused) | set(state_unused) | set(explicit_unused or [])
    undet_all = set(hint_undet) | set(state_undet) | set(explicit_undet or [])
    for ch in sorted(set(used_map) & unused_all):
        issues.append(_issue("unused_channel_mapped",
                             f"board {axis} channel {ch} is mapped to sensor line {used_map[ch]} but also declared unused",
                             correction="either map the channel or confirm it unused; never both",
                             axis=axis, channel=ch, sensor_line=used_map[ch]))
    for ch in sorted(set(used_map) & undet_all):
        issues.append(_issue("undetermined_channel",
                             f"board {axis} channel {ch} is mapped but also marked undetermined",
                             correction="resolve the undetermined state before applying",
                             axis=axis, channel=ch))
    overlap = sorted(unused_all & undet_all)
    if overlap:
        issues.append(_issue("state_conflict", f"board {axis} channels {overlap} are both unused and undetermined",
                             correction="choose exactly one state per channel", axis=axis, channels=overlap))
    valid_used_values = set(v for v in used_map.values() if 1 <= v <= target_count)
    unmapped = [i + 1 for i, v in enumerate(vals) if not isinstance(v, int)]
    unused: set = set()
    undet: set = set()
    for ch in unmapped:
        if ch in undet_all:
            undet.add(ch)
        elif ch in unused_all:
            unused.add(ch)
        elif explicit_present:
            undet.add(ch)
        elif claimed_incomplete:
            undet.add(ch)
        elif len(valid_used_values) >= target_count:
            unused.add(ch)
        else:
            undet.add(ch)
    return used_map, unused, undet


def _validate_axis_values(axis: str, used_map: dict, target_count: int, other_count: int, issues: list):
    """ZH: 校验一轴映射值的范围、角色与重复，返回缺失的传感器线列表。 EN: Validate one axis for range, single-channel role change and duplicates; returns missing sensor lines."""
    for ch in sorted(used_map):
        v = used_map[ch]
        if 1 <= v <= target_count:
            continue
        if 1 <= v <= other_count and other_count != target_count:
            issues.append(_issue("board_role_change",
                                 f"board {axis} channel {ch} maps to {v}, which is a sensor line on the other axis (sensor {other_count} lines on that axis)",
                                 correction="only a whole-axis swap may exchange row/column roles; single mixed channels must be rewired or corrected",
                                 axis=axis, channel=ch, value=v, target_lines=target_count, other_lines=other_count))
        else:
            issues.append(_issue("sensor_line_out_of_range",
                                 f"board {axis} channel {ch} maps to sensor line {v} outside 1..{target_count}",
                                 axis=axis, channel=ch, value=v, target_lines=target_count))
    by_value: dict = {}
    for ch in sorted(used_map):
        v = used_map[ch]
        if 1 <= v <= target_count:
            by_value.setdefault(v, []).append(ch)
    for v in sorted(by_value):
        chs = by_value[v]
        if len(chs) > 1:
            issues.append(_issue("duplicate_sensor_line",
                                 f"sensor {axis} line {v} is mapped from multiple board channels {chs}",
                                 correction="each sensor line has exactly one board channel; keep one and confirm the other unused or remap it",
                                 axis=axis, sensor_line=v, channels=chs))
    mapped_valid = set(by_value)
    missing = sorted(set(range(1, target_count + 1)) - mapped_valid)
    return missing


def _fingerprint_fields(board_rows: int, board_cols: int, sensor_rows: int, sensor_cols: int,
                        axis_swap: bool, row_to_sensor, col_to_sensor, unused_rows, unused_cols,
                        board_meta: dict) -> str:
    """ZH: 映射内容指纹（不含名称/来源/时间；任何通道、尺寸、轴向或板卡签名变化都会改变）。 EN: Mapping content fingerprint (excludes name/source/time; any channel, size, axis or board-signature change alters it)."""
    payload = {
        "schema": GEOMETRY_SCHEMA,
        "board_rows": int(board_rows), "board_cols": int(board_cols),
        "sensor_rows": int(sensor_rows), "sensor_cols": int(sensor_cols),
        "axis_swap": bool(axis_swap),
        "row_to_sensor": [None if v is None else int(v) for v in row_to_sensor],
        "col_to_sensor": [None if v is None else int(v) for v in col_to_sensor],
        "unused_rows": [int(v) for v in unused_rows], "unused_cols": [int(v) for v in unused_cols],
        "board": {k: board_meta.get(k) for k in ("model", "map_id", "rows", "cols", "board_id", "uid_hex",
                                                  "hw_revision", "profile_id", "profile_rev", "rows_pins", "cols_pins")
                  if board_meta.get(k) is not None},
    }
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _finish_analysis(res: dict) -> dict:
    """ZH: 汇总分析结果：ok、主错误码与全部代码。 EN: Finalise an analysis result: ok, primary error code and all codes."""
    seen = []
    for it in res.get("issues") or []:
        code = it.get("code")
        if code and code not in seen:
            seen.append(code)
    ordered = [c for c in _CODE_PRIORITY if c in seen] + [c for c in seen if c not in _CODE_PRIORITY]
    res["codes"] = ordered
    res["primary_code"] = ordered[0] if ordered else None
    res["ok"] = not res.get("issues")
    return res


def _analyze_spec(spec=None, *, info=None, board_rows=None, board_cols=None,
                  expected_sensor=None, require_axis_swap_confirmed: bool = True) -> dict:
    """ZH: 数据驱动的几何分析：从不抛数据错误，返回规范化映射、ok、全部 issues 与稳定代码；供校验、profile 兼容与 UI 预览共用。
    EN: Data-driven geometry analysis: never raises for data errors; returns normalised mapping, ok, all issues and stable codes; shared by validation, profile compatibility and UI preview."""
    issues: list = []
    try:
        doc = _coerce_spec(spec) if spec is not None else {}
    except GeometryError as exc:
        doc = {}
        issues.extend(dict(it) for it in exc.issues)
    schema = doc.get("schema")
    if schema not in (None, "") and str(schema) not in KNOWN_INPUT_SCHEMAS:
        issues.append(_issue("invalid_schema", f"unknown geometry snapshot schema {schema!r}",
                             correction="use arrayreader.array_geometry.v1 or a supported wiring snapshot/candidate",
                             schema=str(schema)))
    info_rows = _int_or_none(getattr(info, "rows", None)) if info is not None else None
    info_cols = _int_or_none(getattr(info, "cols", None)) if info is not None else None
    spec_board = doc.get("board") if isinstance(doc.get("board"), Mapping) else {}
    board_size = doc.get("board_size") if isinstance(doc.get("board_size"), Mapping) else {}
    board_raw_size = doc.get("board_raw_size") if isinstance(doc.get("board_raw_size"), Mapping) else {}
    spec_br = _pick_int(doc.get("board_rows"), doc.get("raw_rows"), spec_board.get("rows"),
                        board_size.get("rows"), board_raw_size.get("rows"))
    spec_bc = _pick_int(doc.get("board_cols"), doc.get("raw_cols"), spec_board.get("cols"),
                        board_size.get("cols"), board_raw_size.get("cols"))
    # ZH: 旧模板可能只给板端→传感器数组；其长度即板端行/列数。 EN: Old templates may only carry board->sensor arrays; their length is the board row/col count.
    for _key in ("row_to_sensor", "row_to_sensor_1based", "row_to_sensor0"):
        if spec_br is None and isinstance(doc.get(_key), (list, tuple)):
            spec_br = len(doc[_key])
            break
    for _key in ("col_to_sensor", "col_to_sensor_1based", "col_to_sensor0"):
        if spec_bc is None and isinstance(doc.get(_key), (list, tuple)):
            spec_bc = len(doc[_key])
            break
    arg_br = _int_or_none(board_rows)
    arg_bc = _int_or_none(board_cols)
    final_br = arg_br if arg_br is not None else (info_rows if info_rows is not None else spec_br)
    final_bc = arg_bc if arg_bc is not None else (info_cols if info_cols is not None else spec_bc)
    res: dict = {
        "ok": False, "issues": issues, "codes": [], "primary_code": None,
        "board_rows": final_br, "board_cols": final_bc,
        "sensor_rows": None, "sensor_cols": None,
        "axis_swap": False, "axis_swap_confirmed": False,
        "row_to_sensor": [], "col_to_sensor": [],
        "sensor_row_to_board": [], "sensor_col_to_board": [],
        "unused_rows": [], "unused_cols": [],
        "unused_board_rows": [], "unused_board_cols": [],
        "undetermined_board_rows": [], "undetermined_board_cols": [],
        "undetermined_sensor_rows": [], "undetermined_sensor_cols": [],
        "used_board_rows": [], "used_board_cols": [],
        "mapping_complete": False, "fingerprint": None,
        "source": str(doc.get("source") or "spec"),
        "name": str(doc.get("name") or doc.get("preset_name") or ""),
        "direction": str(doc.get("direction") or "FWD"),
        "mapping_version": doc.get("mapping_version", doc.get("version", MAPPING_VERSION)),
        "mapping_id": str(doc.get("mapping_id") or doc.get("id") or ""),
        "board": {},
    }
    if (final_br is None or final_bc is None) and info is None and arg_br is None and arg_bc is None \
            and spec_br is None and spec_bc is None and not _looks_like_mapping_doc(doc) \
            and not any(k in doc for k in ("sensor_rows", "sensor_cols", "sensor_size", "sensor", "array_rows", "array_cols")):
        # ZH: 空规格/旧模板默认 L1 12x12 全尺寸恒等；其他缺少几何的情况仍报错。 EN: Empty spec/old template defaults to L1 12x12 full identity; other missing-geometry cases still fail.
        final_br = final_bc = 12
        res["board_rows"], res["board_cols"] = 12, 12
    if final_br is None or final_bc is None or final_br <= 0 or final_bc <= 0:
        issues.append(_issue("board_geometry_unknown",
                             "board rows/cols are unknown; provide INFO or explicit board_rows/board_cols",
                             correction="connect/read INFO for the board before validating a mapping"))
        return _finish_analysis(res)
    if spec_br is not None and spec_br != final_br:
        issues.append(_issue("board_geometry_mismatch", f"mapping board rows {spec_br} != current board rows {final_br}",
                             correction="use the mapping snapshot recorded for this board geometry", mapping_rows=spec_br, board_rows=final_br))
    if spec_bc is not None and spec_bc != final_bc:
        issues.append(_issue("board_geometry_mismatch", f"mapping board cols {spec_bc} != current board cols {final_bc}",
                             correction="use the mapping snapshot recorded for this board geometry", mapping_cols=spec_bc, board_cols=final_bc))
    if arg_br is not None and info_rows is not None and arg_br != info_rows:
        issues.append(_issue("board_geometry_mismatch", f"requested board rows {arg_br} != INFO rows {info_rows}"))
    if arg_bc is not None and info_cols is not None and arg_bc != info_cols:
        issues.append(_issue("board_geometry_mismatch", f"requested board cols {arg_bc} != INFO cols {info_cols}"))
    sig = _board_signature_from_info(info)
    if info is not None:
        def _cmp(label: str, spec_value, info_value):
            if spec_value is not None and info_value is not None and spec_value != info_value:
                issues.append(_issue("board_role_mismatch",
                                     f"mapping board {label} {spec_value!r} does not match current INFO {info_value!r}",
                                     correction="reuse the mapping only on the board identity/role it was recorded for",
                                     field=label, mapping_value=spec_value, info_value=info_value))
        _cmp("model", _pick_int(doc.get("model"), spec_board.get("model")), sig.get("model"))
        _cmp("map_id", _pick_int(doc.get("map_id"), spec_board.get("map_id")), sig.get("map_id"))
        spec_uid = doc.get("uid_hex") or spec_board.get("uid_hex") or spec_board.get("uid")
        if isinstance(spec_uid, (bytes, bytearray)):
            spec_uid = bytes(spec_uid).hex().upper()
        _cmp("uid_hex", str(spec_uid).upper() if spec_uid else None, sig.get("uid_hex"))
        spec_hw = doc.get("hw_revision") or spec_board.get("hw_revision") or spec_board.get("revision")
        _cmp("hw_revision", str(spec_hw) if spec_hw else None, sig.get("hw_revision"))
        spec_profile = _pick_int(spec_board.get("profile_id"), doc.get("profile_id"))
        spec_profile_rev = _pick_int(spec_board.get("profile_rev"), doc.get("profile_rev"))
        if spec_profile is not None and spec_profile_rev is not None:
            _cmp("profile_id", spec_profile, sig.get("profile_id"))
            _cmp("profile_rev", spec_profile_rev, sig.get("profile_rev"))
        for pins_key in ("rows_pins", "cols_pins"):
            if isinstance(spec_board.get(pins_key), (list, tuple)) and sig.get(pins_key) is not None:
                _cmp(pins_key, [int(v) for v in spec_board[pins_key]], list(sig[pins_key]))
        if spec_profile is not None and sig.get("profile_id") is None:
            issues.append(_issue("board_role_mismatch",
                                 "mapping carries a bidirectional profile but current INFO declares no row/column pin sets",
                                 correction="apply bidirectional mappings only within the current INFO-declared row/column sets"))
        spec_board_id = str(doc.get("board_id") or spec_board.get("board_id") or "").strip().upper()
        info_board_id = str(sig.get("board_id") or "").strip().upper()
        known_ids = {"L1": "L1", "L1 V1-MINI": "L1", "L1 V1 MINI": "L1", "SIM": "SIM", "SIM32": "SIM"}
        s_tok = known_ids.get(spec_board_id)
        i_tok = known_ids.get(info_board_id)
        if s_tok is not None and i_tok is not None and s_tok != i_tok:
            issues.append(_issue("board_role_mismatch", f"mapping board_id {spec_board_id!r} != current INFO board {info_board_id!r}",
                                 correction="use the mapping snapshot recorded for this board"))
    res["board"] = _normalize_board_meta(doc, spec_board, info)

    # --- axis swap / confirmation | ZH: 轴向与确认
    axis_swap = bool(doc.get("axis_swap", False))
    if "axis_swap_confirmed" in doc:
        axis_confirmed = bool(doc.get("axis_swap_confirmed"))
    elif str(schema or "") == "arrayreader.wiring.snapshot.v1" or doc.get("applied") is True:
        axis_confirmed = True
    else:
        axis_confirmed = False
    if axis_swap and not axis_confirmed and require_axis_swap_confirmed:
        issues.append(_issue("axis_swap_unconfirmed",
                             "whole-axis swap is requested but not confirmed against the physical wiring and swapped dimensions",
                             correction="verify actual wiring and both output dimensions, then set axis_swap_confirmed=true",
                             note="raw board rows/cols and MCU scan roles never change; only logical coordinates are reinterpreted"))
    res["axis_swap"] = axis_swap
    res["axis_swap_confirmed"] = axis_confirmed

    # --- raw arrays and channel states | ZH: 原始数组与通道状态
    def _first_key(keys):
        for key, zero in keys:
            if key in doc and doc[key] is not None:
                return doc[key], zero, key
        return None, False, None
    r2s_raw, r2s_zero, _k = _first_key((("row_to_sensor", False), ("row_to_sensor_1based", False), ("row_map", False), ("row_to_sensor0", True), ("row_map0", True)))
    c2s_raw, c2s_zero, _k = _first_key((("col_to_sensor", False), ("col_to_sensor_1based", False), ("col_map", False), ("col_to_sensor0", True), ("col_map0", True)))
    sr2b_raw, sr2b_zero, _k = _first_key((("sensor_row_to_board", False), ("sensor_row_to_board_1based", False), ("sensor_row_to_board0", True)))
    sc2b_raw, sc2b_zero, _k = _first_key((("sensor_col_to_board", False), ("sensor_col_to_board_1based", False), ("sensor_col_to_board0", True)))
    has_r2s, has_c2s = r2s_raw is not None, c2s_raw is not None
    has_sr2b, has_sc2b = sr2b_raw is not None, sc2b_raw is not None
    has_channels = isinstance(doc.get("channels"), (list, tuple)) and len(doc.get("channels") or []) > 0
    channels = _parse_channels(doc.get("channels"), final_br, final_bc, issues) if has_channels else {"row": {}, "col": {}}
    has_channels = bool(channels["row"] or channels["col"])
    r2s_vals, r2s_u_hint, r2s_d_hint = _parse_board_array(r2s_raw, final_br, r2s_zero, "row", issues) if has_r2s else ([None] * final_br, set(), set())
    c2s_vals, c2s_u_hint, c2s_d_hint = _parse_board_array(c2s_raw, final_bc, c2s_zero, "col", issues) if has_c2s else ([None] * final_bc, set(), set())
    if has_channels and not (has_r2s or has_c2s or has_sr2b or has_sc2b):
        # ZH: 仅提供通道表时先落成数组，便于推断传感器尺寸并统一校验。 EN: When only a channel table is given, materialise arrays first so sensor size inference and validation are uniform.
        for ch, (target, state) in channels["row"].items():
            if state == STATE_MAPPED and target is not None:
                r2s_vals[ch - 1] = target
            elif state == STATE_UNUSED:
                r2s_u_hint.add(ch)
            else:
                r2s_d_hint.add(ch)
        for ch, (target, state) in channels["col"].items():
            if state == STATE_MAPPED and target is not None:
                c2s_vals[ch - 1] = target
            elif state == STATE_UNUSED:
                c2s_u_hint.add(ch)
            else:
                c2s_d_hint.add(ch)

    sensor_nested = doc.get("sensor") if isinstance(doc.get("sensor"), Mapping) else {}
    sensor_size = doc.get("sensor_size") if isinstance(doc.get("sensor_size"), Mapping) else {}
    explicit_sr = _pick_int(doc.get("sensor_rows"), sensor_nested.get("rows"), sensor_size.get("rows"), doc.get("array_rows"), sensor_nested.get("array_rows"))
    explicit_sc = _pick_int(doc.get("sensor_cols"), sensor_nested.get("cols"), sensor_size.get("cols"), doc.get("array_cols"), sensor_nested.get("array_cols"))
    if (explicit_sr is not None and explicit_sr <= 0) or (explicit_sc is not None and explicit_sc <= 0):
        issues.append(_issue("sensor_size_mismatch", "sensor rows/cols must be positive integers",
                             declared=[explicit_sr, explicit_sc]))
        return _finish_analysis(res)
    no_mapping_input = not (has_r2s or has_c2s or has_sr2b or has_sc2b or has_channels)
    if no_mapping_input:
        r2s_vals = list(range(1, final_br + 1))
        c2s_vals = list(range(1, final_bc + 1))

    def _count_values(vals):
        seen = set()
        for v in vals:
            if isinstance(v, int):
                seen.add(v)
        return len(seen)
    inferred_sr = None
    inferred_sc = None
    if has_sr2b and isinstance(sr2b_raw, (list, tuple)):
        inferred_sr = len(sr2b_raw)
    if has_sc2b and isinstance(sc2b_raw, (list, tuple)):
        inferred_sc = len(sc2b_raw)
    row_array_present = bool(has_r2s or has_channels)
    col_array_present = bool(has_c2s or has_channels)
    if inferred_sr is None and not has_sr2b:
        if axis_swap and col_array_present:
            inferred_sr = _count_values(c2s_vals)
        elif (not axis_swap) and row_array_present:
            inferred_sr = _count_values(r2s_vals)
    if inferred_sc is None and not has_sc2b:
        if axis_swap and row_array_present:
            inferred_sc = _count_values(r2s_vals)
        elif (not axis_swap) and col_array_present:
            inferred_sc = _count_values(c2s_vals)
    if no_mapping_input:
        inferred_sr = final_bc if axis_swap else final_br
        inferred_sc = final_br if axis_swap else final_bc
    sensor_rows = explicit_sr if explicit_sr is not None else inferred_sr
    sensor_cols = explicit_sc if explicit_sc is not None else inferred_sc
    if sensor_rows is None or sensor_cols is None:
        if sensor_rows is None:
            issues.append(_issue("invalid_mapping_length", "cannot determine sensor row count; provide sensor_rows or complete mappings",
                                 correction="set sensor_rows/sensor_cols (e.g. 9x9) or provide row_to_sensor/sensor_row_to_board"))
        if sensor_cols is None:
            issues.append(_issue("invalid_mapping_length", "cannot determine sensor column count; provide sensor_cols or complete mappings",
                                 correction="set sensor_rows/sensor_cols (e.g. 9x9) or provide col_to_sensor/sensor_col_to_board"))
        return _finish_analysis(res)
    sensor_rows, sensor_cols = int(sensor_rows), int(sensor_cols)
    res["sensor_rows"], res["sensor_cols"] = sensor_rows, sensor_cols
    if sensor_rows <= 0 or sensor_cols <= 0:
        issues.append(_issue("sensor_size_mismatch", f"sensor size {sensor_rows}x{sensor_cols} must be positive"))
        return _finish_analysis(res)

    cap_rows = final_bc if axis_swap else final_br
    cap_cols = final_br if axis_swap else final_bc
    if sensor_rows > cap_rows:
        issues.append(_issue("capacity_exceeded_rows",
                             f"sensor rows {sensor_rows} exceed board {'column' if axis_swap else 'row'} capacity {cap_rows}",
                             correction=f"at most {cap_rows} sensor rows on this board axis; total line count alone does not permit 13x8 on a 12x12 board",
                             axis="row", sensor_rows=sensor_rows, capacity=cap_rows, axis_swap=axis_swap))
    if sensor_cols > cap_cols:
        issues.append(_issue("capacity_exceeded_cols",
                             f"sensor cols {sensor_cols} exceed board {'row' if axis_swap else 'column'} capacity {cap_cols}",
                             correction=f"at most {cap_cols} sensor columns on this board axis",
                             axis="col", sensor_cols=sensor_cols, capacity=cap_cols, axis_swap=axis_swap))
    if expected_sensor is not None:
        exp = expected_sensor
        if isinstance(exp, Mapping):
            exp_rows, exp_cols = _int_or_none(exp.get("rows")), _int_or_none(exp.get("cols"))
        elif isinstance(exp, (list, tuple)) and len(exp) == 2:
            exp_rows, exp_cols = _int_or_none(exp[0]), _int_or_none(exp[1])
        else:
            exp_rows = exp_cols = None
        if exp_rows is not None and exp_cols is not None and (sensor_rows, sensor_cols) != (exp_rows, exp_cols):
            issues.append(_issue("sensor_size_mismatch", f"sensor size {sensor_rows}x{sensor_cols} != expected {exp_rows}x{exp_cols}",
                                 correction="choose the sensor profile that matches the actual array size", actual=[sensor_rows, sensor_cols], expected=[exp_rows, exp_cols]))
    if issues and any(it.get("code") in ("capacity_exceeded_rows", "capacity_exceeded_cols") for it in issues):
        res["unused_rows"] = res["unused_board_rows"] = []
        res["unused_cols"] = res["unused_board_cols"] = []
        return _finish_analysis(res)

    # --- inverse arrays | ZH: 反查数组
    sr2b_cap = final_bc if axis_swap else final_br
    sc2b_cap = final_br if axis_swap else final_bc
    sr2b_provided, undet_sensor_rows = _parse_sensor_array(sr2b_raw, "sensor_row_to_board", sr2b_cap, sensor_rows, sr2b_zero, issues) if has_sr2b else ([None] * sensor_rows, set())
    sc2b_provided, undet_sensor_cols = _parse_sensor_array(sc2b_raw, "sensor_col_to_board", sc2b_cap, sensor_cols, sc2b_zero, issues) if has_sc2b else ([None] * sensor_cols, set())
    r2s_from_inv = [None] * final_br
    c2s_from_inv = [None] * final_bc
    inv_conflicts = []
    for i, bch in enumerate(sr2b_provided):
        line = i + 1
        if bch is None:
            continue
        if axis_swap:
            if c2s_from_inv[bch - 1] not in (None, line):
                inv_conflicts.append(("col", bch, c2s_from_inv[bch - 1], line))
            c2s_from_inv[bch - 1] = line
        else:
            if r2s_from_inv[bch - 1] not in (None, line):
                inv_conflicts.append(("row", bch, r2s_from_inv[bch - 1], line))
            r2s_from_inv[bch - 1] = line
    for i, bch in enumerate(sc2b_provided):
        line = i + 1
        if bch is None:
            continue
        if axis_swap:
            if r2s_from_inv[bch - 1] not in (None, line):
                inv_conflicts.append(("row", bch, r2s_from_inv[bch - 1], line))
            r2s_from_inv[bch - 1] = line
        else:
            if c2s_from_inv[bch - 1] not in (None, line):
                inv_conflicts.append(("col", bch, c2s_from_inv[bch - 1], line))
            c2s_from_inv[bch - 1] = line
    for axis, ch, old, new in inv_conflicts:
        issues.append(_issue("mapping_direction_conflict", f"inverse mapping for board {axis} channel {ch} has conflicting sensor lines {old} and {new}",
                             correction="make sensor_row_to_board/sensor_col_to_board the exact inverse of row_to_sensor/col_to_sensor",
                             axis=axis, channel=ch, values=[old, new]))
    # Merge raw and inverse per axis | ZH: 合并正反数组
    if has_r2s or (not has_sr2b and not has_sc2b and not has_channels and not no_mapping_input):
        pass
    r2s_used_raw = has_r2s
    c2s_used_raw = has_c2s
    if not r2s_used_raw:
        if has_sr2b or has_sc2b:
            r2s_vals = list(r2s_from_inv)
        elif has_channels:
            pass
        elif not no_mapping_input:
            r2s_vals = [None] * final_br
    if not c2s_used_raw:
        if has_sr2b or has_sc2b:
            c2s_vals = list(c2s_from_inv)
        elif has_channels:
            pass
        elif not no_mapping_input:
            c2s_vals = [None] * final_bc
    if has_r2s and (has_sr2b or has_sc2b):
        for ch in range(1, final_br + 1):
            a, b = r2s_vals[ch - 1], r2s_from_inv[ch - 1]
            if isinstance(a, int) and isinstance(b, int) and a != b:
                issues.append(_issue("mapping_direction_conflict", f"row_to_sensor[{ch}]={a} disagrees with inverse sensor_row_to_board ({b})",
                                     correction="make both directions describe the same permutation", axis="row", channel=ch, values=[a, b]))
            elif isinstance(a, int) and b is None:
                issues.append(_issue("mapping_direction_conflict", f"row_to_sensor[{ch}]={a} has no matching sensor_row_to_board entry",
                                     correction="provide both directions consistently or omit the inverse array", axis="row", channel=ch))
    if has_c2s and (has_sr2b or has_sc2b):
        for ch in range(1, final_bc + 1):
            a, b = c2s_vals[ch - 1], c2s_from_inv[ch - 1]
            if isinstance(a, int) and isinstance(b, int) and a != b:
                issues.append(_issue("mapping_direction_conflict", f"col_to_sensor[{ch}]={a} disagrees with inverse sensor_col_to_board ({b})",
                                     correction="make both directions describe the same permutation", axis="col", channel=ch, values=[a, b]))
            elif isinstance(a, int) and b is None:
                issues.append(_issue("mapping_direction_conflict", f"col_to_sensor[{ch}]={a} has no matching sensor_col_to_board entry",
                                     correction="provide both directions consistently or omit the inverse array", axis="col", channel=ch))
    # Channels: build missing arrays or cross-check states | ZH: 通道表构建或交叉核对
    if has_channels:
        for axis, dim, vals, idx_map in (("row", final_br, r2s_vals, 0), ("col", final_bc, c2s_vals, 1)):
            for ch, (target, state) in channels[axis].items():
                current = vals[ch - 1]
                if state == STATE_MAPPED and target is not None:
                    if current is None and not (has_r2s or has_c2s or has_sr2b or has_sc2b):
                        vals[ch - 1] = target
                    elif isinstance(current, int) and current != target:
                        issues.append(_issue("mapping_direction_conflict", f"channels says board {axis} {ch} -> sensor {target} but mapping array says {current}",
                                             correction="use one mapping truth; channels and arrays must agree", axis=axis, channel=ch, values=[current, target]))
                    elif current is None and (has_r2s or has_c2s or has_sr2b or has_sc2b):
                        issues.append(_issue("state_conflict", f"channels marks board {axis} {ch} mapped to {target} but the mapping array leaves it unmapped",
                                             correction="resolve the conflicting channel state", axis=axis, channel=ch))
                elif state == STATE_UNUSED:
                    if isinstance(current, int):
                        issues.append(_issue("unused_channel_mapped", f"channels marks board {axis} {ch} unused but mapping array maps it to {current}",
                                             correction="a channel cannot be both mapped and unused", axis=axis, channel=ch))
                elif state == STATE_UNDETERMINED:
                    if isinstance(current, int):
                        issues.append(_issue("undetermined_channel", f"channels marks board {axis} {ch} undetermined but mapping array maps it to {current}",
                                             correction="resolve the undetermined state", axis=axis, channel=ch))

    # --- explicit states | ZH: 显式未接/未确定清单
    def _take_list(keys):
        for key, zero in keys:
            if key in doc and doc[key] is not None:
                return doc[key], zero, True
        return None, False, False
    def _norm_list(raw, zero, dim, axis, kind):
        try:
            return _norm_channel_list(raw, dim, zero_based=zero)
        except Exception as exc:
            issues.append(_issue("channel_list_invalid", f"{kind} {axis} list invalid: {exc}", axis=axis, kind=kind))
            return None
    ur_raw, ur_zero, ur_present = _take_list((("unused_board_rows", False), ("unused_rows", False), ("unused_rows_1based", False), ("unused_rows0", True), ("unused_rows_0", True)))
    uc_raw, uc_zero, uc_present = _take_list((("unused_board_cols", False), ("unused_cols", False), ("unused_cols_1based", False), ("unused_cols0", True), ("unused_cols_0", True)))
    dr_raw, dr_zero, dr_present = _take_list((("undetermined_board_rows", False), ("undetermined_rows", False), ("undetermined_rows_1based", False), ("undetermined_rows0", True), ("undetermined_rows_0", True)))
    dc_raw, dc_zero, dc_present = _take_list((("undetermined_board_cols", False), ("undetermined_cols", False), ("undetermined_cols_1based", False), ("undetermined_cols0", True), ("undetermined_cols_0", True)))
    explicit_unused_rows = _norm_list(ur_raw, ur_zero, final_br, "row", "unused") if ur_present else None
    explicit_unused_cols = _norm_list(uc_raw, uc_zero, final_bc, "col", "unused") if uc_present else None
    explicit_undet_rows = _norm_list(dr_raw, dr_zero, final_br, "row", "undetermined") if dr_present else None
    explicit_undet_cols = _norm_list(dc_raw, dc_zero, final_bc, "col", "undetermined") if dc_present else None
    state_u_r, state_d_r = _normalize_state_map(doc.get("row_state") if "row_state" in doc else doc.get("row_states"), final_br, "row", issues)
    state_u_c, state_d_c = _normalize_state_map(doc.get("col_state") if "col_state" in doc else doc.get("col_states"), final_bc, "col", issues)
    claimed_flag = doc.get("mapping_complete", None)
    claimed_incomplete = claimed_flag is False
    if ur_present and dr_present and explicit_unused_rows is not None and explicit_undet_rows is not None:
        both = set(explicit_unused_rows) & set(explicit_undet_rows)
        if both:
            issues.append(_issue("state_conflict", f"board row channels {sorted(both)} are both unused and undetermined", axis="row", channels=sorted(both)))
    if uc_present and dc_present and explicit_unused_cols is not None and explicit_undet_cols is not None:
        both = set(explicit_unused_cols) & set(explicit_undet_cols)
        if both:
            issues.append(_issue("state_conflict", f"board col channels {sorted(both)} are both unused and undetermined", axis="col", channels=sorted(both)))

    row_target = sensor_cols if axis_swap else sensor_rows
    col_target = sensor_rows if axis_swap else sensor_cols
    row_other = sensor_rows if axis_swap else sensor_cols
    col_other = sensor_cols if axis_swap else sensor_rows
    used_map_r, unused_r, undet_r = _classify_axis("row", r2s_vals, row_target, r2s_u_hint, r2s_d_hint,
                                                   explicit_unused_rows, explicit_undet_rows, state_u_r, state_d_r, claimed_incomplete, issues)
    used_map_c, unused_c, undet_c = _classify_axis("col", c2s_vals, col_target, c2s_u_hint, c2s_d_hint,
                                                   explicit_unused_cols, explicit_undet_cols, state_u_c, state_d_c, claimed_incomplete, issues)
    if has_channels and (has_r2s or has_c2s or has_sr2b or has_sc2b):
        for axis, ch_map, used_map in (("row", channels["row"], used_map_r), ("col", channels["col"], used_map_c)):
            for ch, (_target, state) in ch_map.items():
                if state == STATE_UNUSED and ch not in used_map:
                    unused_r.add(ch) if axis == "row" else unused_c.add(ch)
                elif state == STATE_UNDETERMINED and ch not in used_map:
                    undet_r.add(ch) if axis == "row" else undet_c.add(ch)

    missing_r = _validate_axis_values("row", used_map_r, row_target, row_other, issues)
    missing_c = _validate_axis_values("col", used_map_c, col_target, col_other, issues)
    if undet_r or undet_sensor_rows:
        issues.append(_issue("undetermined_channel",
                             f"row mapping has undetermined channels {sorted(undet_r)} / sensor rows {sorted(undet_sensor_rows)}",
                             correction="confirm every board row as mapped or unused and map every sensor row before applying",
                             axis="row", board_channels=sorted(undet_r), sensor_lines=sorted(undet_sensor_rows)))
    if undet_c or undet_sensor_cols:
        issues.append(_issue("undetermined_channel",
                             f"col mapping has undetermined channels {sorted(undet_c)} / sensor cols {sorted(undet_sensor_cols)}",
                             correction="confirm every board col as mapped or unused and map every sensor col before applying",
                             axis="col", board_channels=sorted(undet_c), sensor_lines=sorted(undet_sensor_cols)))
    if missing_r:
        issues.append(_issue("missing_sensor_line", f"sensor rows {missing_r} are not mapped from any board row",
                             correction="map every sensor row to one board row channel", axis="row", sensor_lines=missing_r))
    if missing_c:
        issues.append(_issue("missing_sensor_line", f"sensor cols {missing_c} are not mapped from any board col",
                             correction="map every sensor col to one board col channel", axis="col", sensor_lines=missing_c))

    # --- canonical inverse arrays | ZH: 规范化反查数组
    sr2b_canon: list = [None] * sensor_rows
    sc2b_canon: list = [None] * sensor_cols
    if not axis_swap:
        for ch, v in used_map_r.items():
            if 1 <= v <= sensor_rows and sr2b_canon[v - 1] is None:
                sr2b_canon[v - 1] = ch
        for ch, v in used_map_c.items():
            if 1 <= v <= sensor_cols and sc2b_canon[v - 1] is None:
                sc2b_canon[v - 1] = ch
    else:
        for ch, v in used_map_c.items():
            if 1 <= v <= sensor_rows and sr2b_canon[v - 1] is None:
                sr2b_canon[v - 1] = ch
        for ch, v in used_map_r.items():
            if 1 <= v <= sensor_cols and sc2b_canon[v - 1] is None:
                sc2b_canon[v - 1] = ch
    if has_sr2b:
        for i in range(sensor_rows):
            a, b = sr2b_provided[i], sr2b_canon[i]
            if a is not None and b is not None and a != b:
                issues.append(_issue("mapping_direction_conflict", f"sensor_row_to_board[{i + 1}]={a} disagrees with board mapping ({b})",
                                     correction="use one mapping truth for both directions", axis="row", sensor_line=i + 1, values=[a, b]))
            elif a is None and b is not None:
                issues.append(_issue("mapping_direction_conflict", f"sensor_row_to_board[{i + 1}] is unmapped but board mapping maps it to {b}",
                                     correction="use one mapping truth for both directions", axis="row", sensor_line=i + 1))
    if has_sc2b:
        for i in range(sensor_cols):
            a, b = sc2b_provided[i], sc2b_canon[i]
            if a is not None and b is not None and a != b:
                issues.append(_issue("mapping_direction_conflict", f"sensor_col_to_board[{i + 1}]={a} disagrees with board mapping ({b})",
                                     correction="use one mapping truth for both directions", axis="col", sensor_line=i + 1, values=[a, b]))
            elif a is None and b is not None:
                issues.append(_issue("mapping_direction_conflict", f"sensor_col_to_board[{i + 1}] is unmapped but board mapping maps it to {b}",
                                     correction="use one mapping truth for both directions", axis="col", sensor_line=i + 1))

    blocking_codes = {"missing_sensor_line", "undetermined_channel", "duplicate_sensor_line", "board_role_change",
                      "sensor_line_out_of_range", "board_channel_out_of_range", "invalid_mapping_value",
                      "invalid_mapping_length", "mapping_direction_conflict", "unused_channel_mapped", "state_conflict"}
    mapping_complete = not any(it.get("code") in blocking_codes for it in issues)
    res.update({
        "row_to_sensor": [v if isinstance(v, int) else None for v in r2s_vals],
        "col_to_sensor": [v if isinstance(v, int) else None for v in c2s_vals],
        "sensor_row_to_board": sr2b_canon,
        "sensor_col_to_board": sc2b_canon,
        "unused_rows": sorted(unused_r), "unused_cols": sorted(unused_c),
        "unused_board_rows": sorted(unused_r), "unused_board_cols": sorted(unused_c),
        "undetermined_board_rows": sorted(undet_r), "undetermined_board_cols": sorted(undet_c),
        "undetermined_sensor_rows": sorted(undet_sensor_rows), "undetermined_sensor_cols": sorted(undet_sensor_cols),
        "used_board_rows": sorted(used_map_r), "used_board_cols": sorted(used_map_c),
        "mapping_complete": bool(mapping_complete),
    })
    if mapping_complete:
        res["fingerprint"] = _fingerprint_fields(final_br, final_bc, sensor_rows, sensor_cols, axis_swap,
                                                 res["row_to_sensor"], res["col_to_sensor"],
                                                 res["unused_rows"], res["unused_cols"], res["board"])
    return _finish_analysis(res)


def _geometry_from_analysis(analysis: dict, *, source: Optional[str] = None) -> "ArrayGeometry":
    """ZH: 由通过校验的分析结果构造 ArrayGeometry；失败时抛出携带全部 issues 的 GeometryError。 EN: Construct ArrayGeometry from a passed analysis; on failure raises GeometryError carrying every issue."""
    if not analysis.get("ok"):
        primary = analysis.get("primary_code") or "geometry_error"
        message = primary
        for it in analysis.get("issues") or []:
            if it.get("code") == primary:
                message = str(it.get("message") or primary)
                break
        raise GeometryError(primary, message, analysis.get("issues") or [],
                            details={"codes": list(analysis.get("codes") or [])})
    return ArrayGeometry(
        board_rows=int(analysis["board_rows"]), board_cols=int(analysis["board_cols"]),
        sensor_rows=int(analysis["sensor_rows"]), sensor_cols=int(analysis["sensor_cols"]),
        axis_swap=bool(analysis.get("axis_swap", False)),
        axis_swap_confirmed=bool(analysis.get("axis_swap_confirmed", False)),
        row_to_sensor=tuple(analysis.get("row_to_sensor") or ()),
        col_to_sensor=tuple(analysis.get("col_to_sensor") or ()),
        unused_rows=tuple(analysis.get("unused_rows") or ()),
        unused_cols=tuple(analysis.get("unused_cols") or ()),
        source=str(source if source is not None else (analysis.get("source") or "spec")),
        name=str(analysis.get("name") or ""),
        direction=str(analysis.get("direction") or "FWD"),
        mapping_version=analysis.get("mapping_version", MAPPING_VERSION),
        mapping_id=str(analysis.get("mapping_id") or ""),
        board=dict(analysis.get("board") or {}),
        fingerprint=str(analysis.get("fingerprint") or ""),
    )


def validate_geometry_spec(spec=None, *, info=None, board_rows=None, board_cols=None,
                           expected_sensor=None, require_axis_swap_confirmed: bool = True,
                           source: Optional[str] = None) -> "ArrayGeometry":
    """ZH: 校验映射规格并返回 ArrayGeometry；容量/重复/越界/角色改变/未确定/轴向未确认等按轴拒绝（13x8 在 12x12 上被拒）。
    EN: Validate a mapping spec and return ArrayGeometry; rejects per axis for capacity, duplicates, out-of-range, role change, undetermined or unconfirmed axis swap (13x8 on 12x12 is rejected)."""
    analysis = _analyze_spec(spec, info=info, board_rows=board_rows, board_cols=board_cols,
                             expected_sensor=expected_sensor,
                             require_axis_swap_confirmed=require_axis_swap_confirmed)
    return _geometry_from_analysis(analysis, source=source)


def analyze_geometry_spec(spec=None, *, info=None, board_rows=None, board_cols=None,
                          expected_sensor=None, require_axis_swap_confirmed: bool = True) -> dict:
    """ZH: 只分析不抛错的公开入口；返回 ok、primary_code、codes、issues 与规范化映射（供 UI/兼容检查）。 EN: Public non-raising analysis entry; returns ok, primary_code, codes, issues and normalised mapping (for UI/compatibility checks)."""
    return _analyze_spec(spec, info=info, board_rows=board_rows, board_cols=board_cols,
                         expected_sensor=expected_sensor,
                         require_axis_swap_confirmed=require_axis_swap_confirmed)


def check_geometry_compatibility(snapshot, *, info=None, expected_sensor=None,
                                 require_axis_swap_confirmed: bool = True,
                                 board_rows=None, board_cols=None) -> dict:
    """ZH: 档案/预设兼容检查（不抛数据错误）：返回 ok、reasons、issues、checks 与可用的 geometry/geometry_snapshot。 EN: Profile/preset compatibility check (never raises for data errors): returns ok, reasons, issues, checks plus usable geometry/geometry_snapshot."""
    analysis = _analyze_spec(snapshot, info=info, board_rows=board_rows, board_cols=board_cols,
                             expected_sensor=expected_sensor,
                             require_axis_swap_confirmed=require_axis_swap_confirmed)
    geo = None
    if analysis.get("ok"):
        try:
            geo = _geometry_from_analysis(analysis)
        except GeometryError as exc:
            analysis["ok"] = False
            analysis["issues"] = list(analysis.get("issues") or []) + list(exc.issues)
            analysis["codes"] = [exc.code] + list(analysis.get("codes") or [])
            analysis["primary_code"] = exc.code
    checks = {
        "board_geometry_matches": not any(it.get("code") in ("board_geometry_mismatch", "board_geometry_unknown") for it in analysis["issues"]),
        "board_role_matches": not any(it.get("code") == "board_role_mismatch" for it in analysis["issues"]),
        "capacity_ok": not any(it.get("code") in ("capacity_exceeded_rows", "capacity_exceeded_cols") for it in analysis["issues"]),
        "bijection_ok": not any(it.get("code") in ("duplicate_sensor_line", "missing_sensor_line", "sensor_line_out_of_range") for it in analysis["issues"]),
        "channels_confirmed": not any(it.get("code") in ("undetermined_channel", "state_conflict") for it in analysis["issues"]),
        "axis_swap_confirmed": not any(it.get("code") == "axis_swap_unconfirmed" for it in analysis["issues"]),
        "sensor_size_matches": not any(it.get("code") == "sensor_size_mismatch" for it in analysis["issues"]),
        "mapping_complete": bool(analysis.get("mapping_complete")),
    }
    return {
        "ok": bool(analysis.get("ok")),
        "reasons": list(analysis.get("codes") or []),
        "primary_code": analysis.get("primary_code"),
        "issues": list(analysis.get("issues") or []),
        "warnings": [],
        "checks": checks,
        "geometry": geo,
        "geometry_snapshot": geo.to_snapshot() if geo is not None else None,
        "mapping_complete": bool(analysis.get("mapping_complete")),
        "board_rows": analysis.get("board_rows"), "board_cols": analysis.get("board_cols"),
        "sensor_rows": analysis.get("sensor_rows"), "sensor_cols": analysis.get("sensor_cols"),
    }


def _mapped_board_cell(geometry: "ArrayGeometry", board_row: int, board_col: int):
    """ZH: 板端一基坐标 → 传感器一基坐标或 None（仅完整几何使用）。 EN: 1-based board cell -> 1-based sensor cell or None (complete geometry only)."""
    return geometry.board_to_sensor(board_row, board_col)


@dataclass(frozen=True, eq=False)
class ArrayGeometry:
    """ZH: 不可变几何快照：板端 rows/cols 与传感器 rows/cols 独立；每轴仅“已用板端通道 ↔ 传感器线”双射，其余为已确认未接。
    轴交换只重新解释坐标（与 WiringCandidate 一致），不改变板端扫描角色；前向/反向索引在构造时预计算，未接格永不参与负索引。
    EN: Immutable geometry snapshot: board rows/cols and sensor rows/cols are independent; each axis is a bijection only between
    used board channels and sensor lines, all others confirmed unused. Axis swap only reinterprets coordinates (matching
    WiringCandidate) and never changes board scan roles; forward/reverse indices are precomputed and unused cells never use negative indexing."""

    board_rows: int
    board_cols: int
    sensor_rows: int
    sensor_cols: int
    axis_swap: bool = False
    axis_swap_confirmed: bool = False
    row_to_sensor: tuple = ()
    col_to_sensor: tuple = ()
    unused_rows: tuple = ()
    unused_cols: tuple = ()
    source: str = "spec"
    name: str = ""
    direction: str = "FWD"
    mapping_version: Any = MAPPING_VERSION
    mapping_id: str = ""
    board: dict = field(default_factory=dict)
    fingerprint: str = ""
    schema: str = GEOMETRY_SCHEMA
    _d: dict = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "board_rows", int(self.board_rows))
        object.__setattr__(self, "board_cols", int(self.board_cols))
        object.__setattr__(self, "sensor_rows", int(self.sensor_rows))
        object.__setattr__(self, "sensor_cols", int(self.sensor_cols))
        object.__setattr__(self, "axis_swap", bool(self.axis_swap))
        object.__setattr__(self, "axis_swap_confirmed", bool(self.axis_swap_confirmed))
        object.__setattr__(self, "row_to_sensor", tuple(None if v is None else int(v) for v in self.row_to_sensor))
        object.__setattr__(self, "col_to_sensor", tuple(None if v is None else int(v) for v in self.col_to_sensor))
        object.__setattr__(self, "unused_rows", tuple(int(v) for v in self.unused_rows))
        object.__setattr__(self, "unused_cols", tuple(int(v) for v in self.unused_cols))
        object.__setattr__(self, "board", dict(self.board or {}))
        self._validate_fields()
        derived = self._derive()
        object.__setattr__(self, "_d", derived)
        computed = _fingerprint_fields(self.board_rows, self.board_cols, self.sensor_rows, self.sensor_cols,
                                       self.axis_swap, self.row_to_sensor, self.col_to_sensor,
                                       self.unused_rows, self.unused_cols, self.board)
        if self.fingerprint and self.fingerprint != computed:
            raise GeometryError("fingerprint_mismatch",
                                "snapshot fingerprint does not match its mapping content; the file may have been edited or corrupted",
                                correction="re-create the mapping snapshot from the confirmed mapping")
        object.__setattr__(self, "fingerprint", computed)

    def _validate_fields(self):
        """ZH: 构造期不变量校验（双射、范围、角色、未接清单一致）；失败抛 GeometryError。 EN: Construction-time invariant checks (bijection, ranges, roles, unused lists); raises GeometryError on failure."""
        br, bc, sr, sc = self.board_rows, self.board_cols, self.sensor_rows, self.sensor_cols
        if min(br, bc, sr, sc) <= 0:
            raise GeometryError("sensor_size_mismatch", f"invalid geometry {br}x{bc} -> {sr}x{sc}")
        if len(self.row_to_sensor) != br or len(self.col_to_sensor) != bc:
            raise GeometryError("invalid_mapping_length", "row_to_sensor/col_to_sensor length must equal board row/col counts")
        row_target = sc if self.axis_swap else sr
        col_target = sr if self.axis_swap else sc
        for axis, vals, target, cap in (("row", self.row_to_sensor, row_target, br), ("col", self.col_to_sensor, col_target, bc)):
            seen = set()
            unused = []
            for ch, v in enumerate(vals, 1):
                if v is None:
                    unused.append(ch)
                    continue
                if not (1 <= v <= target):
                    raise GeometryError("board_role_change" if 1 <= v <= (col_target if axis == "row" else row_target) else "sensor_line_out_of_range",
                                        f"board {axis} channel {ch} maps to {v} outside 1..{target}")
                if v in seen:
                    raise GeometryError("duplicate_sensor_line", f"sensor {axis} line {v} mapped more than once")
                seen.add(v)
            if len(seen) != target:
                missing = sorted(set(range(1, target + 1)) - seen)
                raise GeometryError("missing_sensor_line", f"sensor {axis} lines {missing} are not mapped")
            declared_unused = tuple(self.unused_rows if axis == "row" else self.unused_cols)
            if tuple(sorted(declared_unused)) != tuple(sorted(unused)):
                raise GeometryError("unused_list_mismatch", f"board {axis} unused list {sorted(declared_unused)} != unmapped channels {unused}")

    def _derive(self) -> dict:
        """ZH: 预计算正/反索引与掩码；所有前向索引非负，反向索引的 -1 仅作掩码说明、绝不用于取值。 EN: Precompute forward/reverse indices and masks; all forward indices are non-negative and reverse -1 is descriptive only and never indexed."""
        br, bc, sr, sc = self.board_rows, self.board_cols, self.sensor_rows, self.sensor_cols
        sr2b: list = [None] * sr
        sc2b: list = [None] * sc
        if not self.axis_swap:
            for r0, v in enumerate(self.row_to_sensor):
                if v is not None:
                    sr2b[v - 1] = r0 + 1
            for c0, v in enumerate(self.col_to_sensor):
                if v is not None:
                    sc2b[v - 1] = c0 + 1
            row_board0 = np.array([sr2b[i] - 1 for i in range(sr)], dtype=np.int64)
            col_board0 = np.array([sc2b[j] - 1 for j in range(sc)], dtype=np.int64)
            forward = (row_board0[:, None] * bc + col_board0[None, :]).reshape(-1)
            row_axis, col_axis = "row", "col"
        else:
            for c0, v in enumerate(self.col_to_sensor):
                if v is not None:
                    sr2b[v - 1] = c0 + 1
            for r0, v in enumerate(self.row_to_sensor):
                if v is not None:
                    sc2b[v - 1] = r0 + 1
            col_board0 = np.array([sr2b[i] - 1 for i in range(sr)], dtype=np.int64)
            row_board0 = np.array([sc2b[j] - 1 for j in range(sc)], dtype=np.int64)
            forward = (row_board0[None, :] * bc + col_board0[:, None]).reshape(-1)
            row_axis, col_axis = "col", "row"
        if any(v is None for v in sr2b) or any(v is None for v in sc2b):
            raise GeometryError("missing_sensor_line", "mapping is incomplete; use validate_geometry_spec to inspect missing lines")
        if int(forward.min()) < 0 or int(forward.max()) >= br * bc:
            raise GeometryError("invalid_mapping_length", "forward board index outside raw frame")
        reverse = np.full(br * bc, -1, dtype=np.int64)
        reverse[forward] = np.arange(forward.size, dtype=np.int64)
        used_mask = reverse >= 0
        used_mask_2d = used_mask.reshape(br, bc)
        unused_mask_2d = ~used_mask_2d
        return {
            "sensor_row_to_board": tuple(int(v) for v in sr2b),
            "sensor_col_to_board": tuple(int(v) for v in sc2b),
            "sensor_row_board_axis": row_axis,
            "sensor_col_board_axis": col_axis,
            "forward": forward,
            "reverse": reverse,
            "used_mask": used_mask,
            "used_mask_2d": used_mask_2d,
            "unused_mask_2d": unused_mask_2d,
            "used_flat": np.flatnonzero(used_mask),
            "unused_flat": np.flatnonzero(~used_mask),
        }

    # ---- basic properties | ZH: 基本属性
    @property
    def board_points(self) -> int:
        """ZH: 板端原始测点数（L1 144）。 EN: Raw board point count (L1: 144)."""
        return self.board_rows * self.board_cols

    @property
    def sensor_points(self) -> int:
        """ZH: 传感器逻辑测点数（9x9=81；未接格不计）。 EN: Sensor logical point count (9x9 = 81; unused cells excluded)."""
        return self.sensor_rows * self.sensor_cols

    @property
    def unused_points(self) -> int:
        """ZH: 未接交叉组合数（12x12 上的 9x9 = 63）。 EN: Unused cross-point count (9x9 on 12x12 = 63)."""
        return self.board_points - self.sensor_points

    @property
    def sensor_row_to_board(self) -> tuple:
        """ZH: 传感器行 → 板端一基通道（正常为板端行，轴交换为板端列）。 EN: Sensor row -> 1-based board channel (board row normally, board column when swapped)."""
        return self._d["sensor_row_to_board"]

    @property
    def sensor_col_to_board(self) -> tuple:
        """ZH: 传感器列 → 板端一基通道（正常为板端列，轴交换为板端行）。 EN: Sensor col -> 1-based board channel (board column normally, board row when swapped)."""
        return self._d["sensor_col_to_board"]

    @property
    def sensor_row_board_axis(self) -> str:
        """ZH: 传感器行对应板端轴（row/col）。 EN: Board axis that feeds sensor rows (row/col)."""
        return self._d["sensor_row_board_axis"]

    @property
    def sensor_col_board_axis(self) -> str:
        """ZH: 传感器列对应板端轴（row/col）。 EN: Board axis that feeds sensor cols (row/col)."""
        return self._d["sensor_col_board_axis"]

    def used_board_rows(self) -> list:
        """ZH: 已用板端行（一基，升序）。 EN: Used 1-based board rows (ascending)."""
        return [i + 1 for i, v in enumerate(self.row_to_sensor) if v is not None]

    def used_board_cols(self) -> list:
        """ZH: 已用板端列（一基，升序）。 EN: Used 1-based board cols (ascending)."""
        return [i + 1 for i, v in enumerate(self.col_to_sensor) if v is not None]

    def unused_board_rows(self) -> list:
        """ZH: 已确认未接板端行（一基，升序）。 EN: Confirmed-unused 1-based board rows (ascending)."""
        return list(self.unused_rows)

    def unused_board_cols(self) -> list:
        """ZH: 已确认未接板端列（一基，升序）。 EN: Confirmed-unused 1-based board cols (ascending)."""
        return list(self.unused_cols)

    def unused_cells(self) -> list:
        """ZH: 未接的板端交叉点列表 [(board_row, board_col)]（一基）。 EN: Unused board cross-points as [(board_row, board_col)] (1-based)."""
        return [(int(i) // self.board_cols + 1, int(i) % self.board_cols + 1) for i in self._d["unused_flat"]]

    def used_flat_indices(self) -> np.ndarray:
        """ZH: 已用板端格的一维索引（升序副本）。 EN: Flat board indices of used cells (ascending copy)."""
        return self._d["used_flat"].copy()

    def unused_flat_indices(self) -> np.ndarray:
        """ZH: 未接板端格的一维索引（升序副本）。 EN: Flat board indices of unused cells (ascending copy)."""
        return self._d["unused_flat"].copy()

    def forward_flat_indices(self) -> np.ndarray:
        """ZH: 传感器行优先一维位置 → 板端行优先一维位置（长度 81，全部非负）。 EN: Sensor row-major flat position -> board row-major flat position (length 81, all non-negative)."""
        return self._d["forward"].copy()

    def reverse_flat_indices(self) -> np.ndarray:
        """ZH: 板端一维位置 → 传感器一维位置；未接格为 -1，仅用于掩码/诊断，绝不作为索引。 EN: Board flat position -> sensor flat position; -1 for unused cells, for masks/diagnostics only and never used as an index."""
        return self._d["reverse"].copy()

    def board_used_mask(self) -> np.ndarray:
        """ZH: (board_rows, board_cols) 布尔掩码，True=已接。 EN: Boolean mask (board_rows, board_cols); True = used."""
        return self._d["used_mask_2d"].copy()

    def board_unused_mask(self) -> np.ndarray:
        """ZH: (board_rows, board_cols) 布尔掩码，True=已确认未接（诊断灰显）。 EN: Boolean mask (board_rows, board_cols); True = confirmed unused (grey in diagnostics)."""
        return self._d["unused_mask_2d"].copy()

    # ---- coordinate helpers | ZH: 坐标换算
    def sensor_flat_index(self, sensor_row: int, sensor_col: int) -> int:
        """ZH: 传感器一基坐标 → 逻辑一维索引。 EN: 1-based sensor coordinate -> logical flat index."""
        r, c = int(sensor_row), int(sensor_col)
        if not (1 <= r <= self.sensor_rows and 1 <= c <= self.sensor_cols):
            raise IndexError(f"sensor cell ({sensor_row}, {sensor_col}) outside {self.sensor_rows}x{self.sensor_cols}")
        return (r - 1) * self.sensor_cols + (c - 1)

    def board_flat_index(self, sensor_row: int, sensor_col: int) -> int:
        """ZH: 传感器一基坐标 → 板端行优先一维索引（用于原始帧/历史/导出对齐）。 EN: 1-based sensor coordinate -> flat board row-major index (for raw frames/history/export alignment)."""
        return int(self._d["forward"][self.sensor_flat_index(sensor_row, sensor_col)])

    def sensor_to_board(self, sensor_row: int, sensor_col: int):
        """ZH: 传感器一基坐标 → (board_row, board_col) 一基；越界抛 IndexError。 EN: 1-based sensor coordinate -> 1-based (board_row, board_col); raises IndexError when out of range."""
        idx = self.board_flat_index(sensor_row, sensor_col)
        return (idx // self.board_cols + 1, idx % self.board_cols + 1)

    def board_to_sensor(self, board_row: int, board_col: int):
        """ZH: 板端一基坐标 → (sensor_row, sensor_col) 一基；未接或越界返回 None。 EN: 1-based board coordinate -> 1-based (sensor_row, sensor_col); None when unused or out of range."""
        r, c = int(board_row), int(board_col)
        if not (1 <= r <= self.board_rows and 1 <= c <= self.board_cols):
            return None
        flat = (r - 1) * self.board_cols + (c - 1)
        if not bool(self._d["used_mask"][flat]):
            return None
        s = int(self._d["reverse"][flat])
        return (s // self.sensor_cols + 1, s % self.sensor_cols + 1)

    def sensor_flat_to_board_flat(self, sensor_flat: int) -> int:
        """ZH: 传感器行优先一维索引 → 板端行优先一维索引。 EN: Sensor row-major flat index -> board row-major flat index."""
        i = int(sensor_flat)
        if not (0 <= i < self.sensor_points):
            raise IndexError(f"sensor flat index {sensor_flat} outside 0..{self.sensor_points - 1}")
        return int(self._d["forward"][i])

    def board_flat_to_sensor_flat(self, board_flat: int):
        """ZH: 板端一维索引 → 传感器一维索引；未接返回 None（不使用 -1 索引）。 EN: Board flat index -> sensor flat index; None when unused (never indexes with -1)."""
        i = int(board_flat)
        if not (0 <= i < self.board_points):
            raise IndexError(f"board flat index {board_flat} outside 0..{self.board_points - 1}")
        if not bool(self._d["used_mask"][i]):
            return None
        return int(self._d["reverse"][i])

    # ---- matrix conversion | ZH: 矩阵转换
    def _board_flat(self, raw_codes) -> np.ndarray:
        """ZH: 规范化为板端一维码数组并校验长度。 EN: Normalise raw codes to a flat board array and validate length."""
        arr = np.asarray(raw_codes)
        if arr.ndim == 2 and arr.shape != (self.board_rows, self.board_cols):
            if arr.size != self.board_points:
                raise ValueError(f"expected {self.board_rows}x{self.board_cols} board matrix, got {arr.shape}")
        if arr.size != self.board_points:
            raise ValueError(f"expected {self.board_points} board codes, got {arr.size}")
        return arr.reshape(-1)

    def to_sensor(self, raw_codes) -> np.ndarray:
        """ZH: 板端原始码矩阵 (12x12 或 144) → 传感器逻辑码矩阵 (rows x cols)，按笛卡尔积一次搬运；质量/原码与点同行。 EN: Raw board code matrix (12x12 or 144) -> sensor logical matrix (rows x cols) moved once by Cartesian product; quality/raw codes travel with the point."""
        flat = self._board_flat(raw_codes)
        out = flat[self._d["forward"]]
        return out.reshape(self.sensor_rows, self.sensor_cols).copy()

    def to_sensor_flat(self, raw_codes) -> np.ndarray:
        """ZH: 同上但返回行优先一维逻辑码（长度 81）。 EN: Same as to_sensor but returns flat row-major logical codes (length 81)."""
        return self.to_sensor(raw_codes).reshape(-1).copy()

    def to_board(self, sensor_data, *, fill=None, shape: str = "matrix") -> np.ndarray:
        """ZH: 传感器数据反填为板端 12x12；未接格使用显式 fill（浮点默认 NaN、整数默认 0、可传 r16.INVALID）；永不使用 -1 索引。 EN: Fill sensor data back into the 12x12 board; unused cells get the explicit fill (NaN for float, 0 for int, or pass r16.INVALID); never indexes with -1."""
        arr = np.asarray(sensor_data)
        if arr.size != self.sensor_points:
            raise ValueError(f"expected {self.sensor_points} sensor values, got {arr.size}")
        flat = arr.reshape(-1)
        if fill is None:
            if arr.dtype.kind == "f":
                fill = np.nan
            elif arr.dtype.kind == "b":
                fill = False
            elif arr.dtype.kind in "iu":
                fill = 0
        if fill is None:
            board = np.empty(self.board_points, dtype=object)
            board[:] = None
            board[self._d["forward"]] = flat
        else:
            dtype = np.result_type(arr.dtype, np.asarray(fill).dtype)
            board = np.full(self.board_points, fill, dtype=dtype)
            board[self._d["forward"]] = flat.astype(dtype, copy=False)
        return board.reshape(self.board_rows, self.board_cols).copy() if shape == "matrix" else board.copy()

    def sensor_quality(self, raw_codes) -> np.ndarray:
        """ZH: 逻辑质量 ID 矩阵（0 正常/1 保留/2 饱和/3 超范围/4 无效）；坏点保留在原坐标。 EN: Logical quality-id matrix (0 ok/1 reserved/2 saturated/3 over-range/4 invalid); bad points stay at their coordinates."""
        return r16.quality_codes(self.to_sensor(raw_codes))

    def sensor_ohms(self, raw_codes) -> np.ndarray:
        """ZH: 逻辑电阻矩阵（Ω，无效/保留为 NaN）；只含已接点。 EN: Logical resistance matrix (ohm, NaN for invalid/reserved); used points only."""
        return r16.decode_codes(self.to_sensor(raw_codes))

    def logical_quality_counts(self, raw_codes) -> list:
        """ZH: 逻辑 9x9 的五类质量计数 [ok, reserved, saturated, over_range, invalid]；未接格不参与。 EN: Five quality counts over logical 9x9 codes [ok, reserved, saturated, over_range, invalid]; unused cells excluded."""
        q = self.sensor_quality(raw_codes).reshape(-1)
        return [int(v) for v in np.bincount(q, minlength=5)[:5]]

    def mean_ohms(self, raw_codes) -> float:
        """ZH: 逻辑有效点平均电阻（Ω）；未接格永不参与。 EN: Mean resistance over logical valid points (ohm); unused cells never participate."""
        ohm = self.sensor_ohms(raw_codes)
        okv = ohm[np.isfinite(ohm)]
        return float(okv.mean()) if okv.size else float("nan")

    def colormap_range(self, raw_codes):
        """ZH: 仅供逻辑热图/色标的范围 (lo, hi)，仅由有效逻辑点计算；无有效点时回退 (1.0, 2.0)。 EN: Logical heatmap/colour-scale range (lo, hi) computed only from valid logical points; falls back to (1.0, 2.0) when none."""
        ohm = self.sensor_ohms(raw_codes)
        okv = ohm[np.isfinite(ohm)]
        if okv.size == 0:
            return (1.0, 2.0)
        lo, hi = float(okv.min()), float(okv.max())
        if hi <= lo:
            hi = lo + max(1.0, abs(lo) * 0.05)
        return (lo, hi)

    def logical_stats(self, raw_codes) -> dict:
        """ZH: 逻辑统计（点数/有效/坏点/质量分类/峰谷均）；只统计 81 个已接逻辑点，未接 63 格不影响任何数值。 EN: Logical stats (counts/valid/bad/quality classes/min-max-mean) over the 81 used logical points only; the 63 unused cells never affect any value."""
        ohm = self.sensor_ohms(raw_codes)
        q = self.sensor_quality(raw_codes).reshape(-1)
        counts = [int(v) for v in np.bincount(q, minlength=5)[:5]]
        okv = ohm[np.isfinite(ohm)]
        labels = ("ok", "reserved", "saturated", "over_range", "invalid")
        return {
            "total_points": self.sensor_points,
            "valid": counts[0],
            "bad": int(sum(counts[1:])),
            "quality_counts": counts,
            "quality_by_name": {labels[i]: counts[i] for i in range(5)},
            "min_ohm": float(okv.min()) if okv.size else float("nan"),
            "max_ohm": float(okv.max()) if okv.size else float("nan"),
            "mean_ohm": float(okv.mean()) if okv.size else float("nan"),
            "unused_excluded": True,
            "unused_points": self.unused_points,
        }

    def alarm_mask(self, raw_codes, lo: Optional[float] = None, hi: Optional[float] = None) -> np.ndarray:
        """ZH: 逻辑报警/越限掩码 (sensor_rows, sensor_cols)：无效或超出 [lo, hi] 为 True；只作用于逻辑点，未接格被排除。 EN: Logical alarm/limit mask (sensor_rows, sensor_cols): True when invalid or outside [lo, hi]; applies to logical points only so unused cells are excluded."""
        ohm = self.sensor_ohms(raw_codes)
        finite = np.isfinite(ohm)
        auto_lo, auto_hi = self.colormap_range(raw_codes)
        lo_v = auto_lo if lo is None else float(lo)
        hi_v = auto_hi if hi is None else float(hi)
        with np.errstate(invalid="ignore"):
            mask = (~finite) | (ohm < lo_v) | (ohm > hi_v)
        return mask.astype(bool)

    def unused_activity(self, raw_codes) -> dict:
        """ZH: 未接通道的原始响应摘要：正常未接不影响逻辑；若未接格出现可解码有效读数，仅建议复查，绝不自动重新绑定或缩小尺寸。 EN: Raw-response summary for unused channels: normally irrelevant to logic; a decodable valid reading on an unused cell only suggests review and never auto-rebinds or shrinks the array."""
        flat = self._board_flat(raw_codes).astype(np.uint16, copy=False)
        ok_count = 0
        non_invalid = 0
        active = []
        for bflat in self._d["unused_flat"]:
            code = int(flat[int(bflat)])
            qname = r16.quality_of(code)
            if qname == "ok":
                ok_count += 1
                active.append({
                    "board_row": int(bflat) // self.board_cols + 1,
                    "board_col": int(bflat) % self.board_cols + 1,
                    "code": code,
                    "quality": qname,
                    "ohm": float(r16.decode_ohms(code)),
                })
            if qname != "invalid":
                non_invalid += 1
        return {
            "unused_points": int(self.unused_points),
            "unused_ok_count": int(ok_count),
            "unused_non_invalid_count": int(non_invalid),
            "active_unused_cells": active,
            "review_suggested": bool(ok_count > 0),
            "auto_rebind": False,
            "note": "unused channels are physically unconnected; a finite/valid response only suggests checking the wiring and never rebinds or trims the geometry",
        }

    def line_quality_summary(self, raw_codes) -> dict:
        """ZH: 逐逻辑行/列质量汇总：整行/整列全坏只作为“坏线”提示，保留原坐标/质量，绝不自动缩尺寸或标未接。 EN: Per logical row/col quality summary: an all-bad row/col is reported as a bad-line hint only; coordinates/quality stay and the geometry is never auto-shrunk or marked unused."""
        q = self.sensor_quality(raw_codes)
        bad = q != 0
        rows = []
        for r in range(self.sensor_rows):
            b = int(bad[r, :].sum())
            rows.append({"line": r + 1, "total": self.sensor_cols, "bad": b, "ok": self.sensor_cols - b, "all_bad": bool(b == self.sensor_cols)})
        cols = []
        for c in range(self.sensor_cols):
            b = int(bad[:, c].sum())
            cols.append({"line": c + 1, "total": self.sensor_rows, "bad": b, "ok": self.sensor_rows - b, "all_bad": bool(b == self.sensor_rows)})
        return {
            "sensor_rows": rows, "sensor_cols": cols,
            "bad_sensor_rows": [x["line"] for x in rows if x["all_bad"]],
            "bad_sensor_cols": [x["line"] for x in cols if x["all_bad"]],
            "note": "bad lines remain mapped logical points and count in quality; they are never treated as unused and never shrink the array",
        }

    def analyse(self, raw_codes) -> "LogicalObservation":
        """ZH: 一帧逻辑观测（仅已接点参与统计/色标/报警/压力输入）；含未接活动与坏线提示。 EN: One-frame logical observation (only used points participate in stats/colour scale/alarm/pressure inputs), including unused activity and bad-line hints."""
        board = self._board_flat(raw_codes).astype(np.uint16, copy=True).reshape(self.board_rows, self.board_cols)
        sensor = self.to_sensor(board.reshape(-1))
        if sensor.dtype != np.uint16:
            sensor = sensor.astype(np.uint16)
        quality = r16.quality_codes(sensor)
        ohms = r16.decode_codes(sensor)
        counts = [int(v) for v in np.bincount(quality.reshape(-1), minlength=5)[:5]]
        stats = self.logical_stats(board.reshape(-1))
        return LogicalObservation(
            geometry=self, board_codes=board, sensor_codes=sensor, sensor_quality=quality,
            sensor_ohms=ohms, quality_counts=counts, stats=stats,
            colormap_range=self.colormap_range(board.reshape(-1)),
            unused_activity=self.unused_activity(board.reshape(-1)),
            line_summary=self.line_quality_summary(board.reshape(-1)),
            total_points=self.sensor_points, valid_points=counts[0], bad_points=int(sum(counts[1:])),
        )

    def board_diagnostic(self, raw_codes) -> "BoardDiagnostic":
        """ZH: 只读板端 12x12 诊断快照（保留原始读数值/质量；未接格标灰语义且不当作坏点）。 EN: Read-only 12x12 board diagnostic snapshot (keeps raw readings/quality; unused cells carry grey semantics and are never bad points)."""
        return BoardDiagnostic.from_geometry(self, raw_codes)

    def sensor_view(self, rows=None, cols=None, *, label: str = "") -> "SensorView":
        """ZH: 创建显示/导出裁剪视图（一基闭区间，如 rows=(1,9), cols=(1,9)）；隐藏线仍属于网络，不成为未接。 EN: Create a display/export crop view (1-based inclusive ranges, e.g. rows=(1,9), cols=(1,9)); hidden lines remain part of the network and never become unused."""
        def _range(value, total, what):
            if value is None:
                return 1, total
            if isinstance(value, (list, tuple)) and len(value) == 2:
                a, b = _int_or_none(value[0]), _int_or_none(value[1])
            elif isinstance(value, range):
                a, b = value.start, value.stop - 1
            else:
                a = b = _int_or_none(value)
            if a is None or b is None or not (1 <= a <= b <= total):
                raise ValueError(f"{what} view range {value!r} outside 1..{total}")
            return int(a), int(b)
        r0, r1 = _range(rows, self.sensor_rows, "row")
        c0, c1 = _range(cols, self.sensor_cols, "col")
        return SensorView(geometry=self, row_start=r0, row_end=r1, col_start=c0, col_end=c1, label=label)

    def to_snapshot(self) -> dict:
        """ZH: JSON 安全、可直接存入档案/记录/导出映射的快照（1 基；键与 csv_export/接线快照兼容）。 EN: JSON-safe snapshot for profiles/records/export mapping (1-based; keys compatible with csv_export and wiring snapshots)."""
        channels = []
        for i, v in enumerate(self.row_to_sensor, 1):
            channels.append({"group": "row", "board": i, "target": v, "state": STATE_MAPPED if v is not None else STATE_UNUSED})
        for i, v in enumerate(self.col_to_sensor, 1):
            channels.append({"group": "col", "board": i, "target": v, "state": STATE_MAPPED if v is not None else STATE_UNUSED})
        snapshot = {
            "schema": GEOMETRY_SCHEMA,
            "mapping_version": self.mapping_version,
            "version": str(self.mapping_version),
            "fingerprint": self.fingerprint,
            "board_rows": self.board_rows, "board_cols": self.board_cols,
            "sensor_rows": self.sensor_rows, "sensor_cols": self.sensor_cols,
            "axis_swap": self.axis_swap, "axis_swap_confirmed": self.axis_swap_confirmed,
            "row_to_sensor": list(self.row_to_sensor),
            "col_to_sensor": list(self.col_to_sensor),
            "sensor_row_to_board": list(self.sensor_row_to_board),
            "sensor_col_to_board": list(self.sensor_col_to_board),
            "unused_rows0": [int(v) - 1 for v in self.unused_rows],
            "unused_cols0": [int(v) - 1 for v in self.unused_cols],
            "unused_board_rows": list(self.unused_rows), "unused_board_cols": list(self.unused_cols),
            "undetermined_board_rows": [], "undetermined_board_cols": [],
            "undetermined_sensor_rows": [], "undetermined_sensor_cols": [],
            "used_board_rows": self.used_board_rows(), "used_board_cols": self.used_board_cols(),
            "row_state": {str(ch): STATE_UNUSED for ch in self.unused_rows},
            "col_state": {str(ch): STATE_UNUSED for ch in self.unused_cols},
            "mapping_complete": True,
            "channels": channels,
            "source": self.source, "name": self.name, "direction": self.direction,
            "coordinate_system": COORDINATE_SYSTEM_SENSOR, "coordinate_base": 1,
            "board": dict(self.board),
            "unused_semantics": dict(UNUSED_SEMANTICS),
            "coordinate_note": ("sensor coordinate output: S[sensor_row, sensor_col] = D[row_to_sensor[sensor_row]-1, col_to_sensor[sensor_col]-1] "
                                "(axis_swap=false); axis_swap=true swaps the row/column roles of the two arrays; all arrays 1-based unless suffixed 0"),
        }
        if self.mapping_id:
            snapshot["mapping_id"] = self.mapping_id
        return snapshot

    def to_dict(self) -> dict:
        """ZH: 同 to_snapshot（csv_export 与档案库可直接传入对象）。 EN: Alias of to_snapshot (csv_export and profile stores can pass this object directly)."""
        return self.to_snapshot()

    def mapping_dict(self) -> dict:
        """ZH: 同 to_snapshot。 EN: Alias of to_snapshot."""
        return self.to_snapshot()

    def describe(self) -> dict:
        """ZH: UI/日志用摘要（不依赖翻译）。 EN: Summary for UI/logs (translation-free)."""
        return {
            "board": f"{self.board_rows}x{self.board_cols}", "sensor": f"{self.sensor_rows}x{self.sensor_cols}",
            "board_points": self.board_points, "sensor_points": self.sensor_points,
            "unused_points": self.unused_points,
            "unused_rows": list(self.unused_rows), "unused_cols": list(self.unused_cols),
            "used_rows": self.used_board_rows(), "used_cols": self.used_board_cols(),
            "axis_swap": self.axis_swap, "axis_swap_confirmed": self.axis_swap_confirmed,
            "sensor_row_to_board": list(self.sensor_row_to_board),
            "sensor_col_to_board": list(self.sensor_col_to_board),
            "source": self.source, "name": self.name, "direction": self.direction,
            "fingerprint": self.fingerprint,
            "bad_points_are_not_unused": True,
        }

    # ---- constructors | ZH: 构造入口
    @classmethod
    def identity(cls, board_rows=None, board_cols=None, *, info=None, board=None, source: str = "identity",
                 name: str = "", direction: str = "FWD", mapping_id: str = "") -> "ArrayGeometry":
        """ZH: 全尺寸恒等映射（旧模板/旧记录默认；12x12→12x12，无未接线）。 EN: Full-size identity mapping (legacy template/record default; 12x12->12x12, no unused channels)."""
        if info is not None:
            if board_rows is None:
                board_rows = getattr(info, "rows", None)
            if board_cols is None:
                board_cols = getattr(info, "cols", None)
        br = _int_or_none(board_rows)
        bc = _int_or_none(board_cols)
        if br is None and bc is None:
            br = bc = 12
        if br is None:
            br = bc
        if bc is None:
            bc = br
        if br is None or bc is None or br <= 0 or bc <= 0:
            raise GeometryError("board_geometry_unknown", "identity geometry needs positive board rows/cols or INFO")
        meta = dict(board or {})
        if info is not None:
            sig = _board_signature_from_info(info)
            for key in ("model", "map_id", "rows", "cols", "board_id", "uid_hex", "hw_revision", "profile_id",
                        "profile_rev", "rows_pins", "cols_pins"):
                if key in sig and key not in meta:
                    meta[key] = sig[key]
            meta["rows"], meta["cols"] = br, bc
        return cls(board_rows=br, board_cols=bc, sensor_rows=br, sensor_cols=bc,
                   axis_swap=False, axis_swap_confirmed=False,
                   row_to_sensor=tuple(range(1, br + 1)), col_to_sensor=tuple(range(1, bc + 1)),
                   unused_rows=(), unused_cols=(), source=source, name=name, direction=direction,
                   mapping_id=mapping_id, board=meta)

    @classmethod
    def from_spec(cls, spec=None, *, info=None, board_rows=None, board_cols=None, expected_sensor=None,
                  require_axis_swap_confirmed: bool = True, source: Optional[str] = None) -> "ArrayGeometry":
        """ZH: 由普通规格/字典/接线候选/映射快照校验并构造；失败抛 GeometryError。 EN: Validate and construct from a plain spec/dict/wiring candidate/mapping snapshot; raises GeometryError on failure."""
        return validate_geometry_spec(spec, info=info, board_rows=board_rows, board_cols=board_cols,
                                      expected_sensor=expected_sensor,
                                      require_axis_swap_confirmed=require_axis_swap_confirmed, source=source)

    @classmethod
    def from_mapping(cls, mapping_doc, *, info=None, board_rows=None, board_cols=None, expected_sensor=None,
                     require_axis_swap_confirmed: bool = True, source: Optional[str] = None) -> "ArrayGeometry":
        """ZH: from_spec 的别名（面向档案库/回放恢复映射快照）。 EN: Alias of from_spec (for profile stores/replay restoring mapping snapshots)."""
        return cls.from_spec(mapping_doc, info=info, board_rows=board_rows, board_cols=board_cols,
                             expected_sensor=expected_sensor,
                             require_axis_swap_confirmed=require_axis_swap_confirmed, source=source)

    @classmethod
    def from_wiring_candidate(cls, candidate, *, info=None, **kwargs) -> "ArrayGeometry":
        """ZH: 由 wiring_gesture.WiringCandidate（或 to_dict）构造；未确认的轴交换会被拒绝。 EN: Build from wiring_gesture.WiringCandidate (or to_dict); unconfirmed axis swap is rejected."""
        return geometry_from_wiring_candidate(candidate, info=info, **kwargs)

    @classmethod
    def from_wiring_map(cls, obj, *, info=None, **kwargs) -> "ArrayGeometry":
        """ZH: 由 wiring_map.WiringMap / 稀疏快照 / 字典构造（惰性导入 wiring_map，缺失时仍按字典/鸭子类型工作）。 EN: Build from wiring_map.WiringMap / sparse snapshot / dict (lazy wiring_map import; still works via dict/duck typing when absent)."""
        return geometry_from_wiring_map(obj, info=info, **kwargs)

    @classmethod
    def from_legacy_info(cls, info, **kwargs) -> "ArrayGeometry":
        """ZH: 旧记录/旧模板按 INFO 的板端尺寸取恒等映射（无接线快照时的兼容默认）。 EN: Legacy records/templates use the INFO board size as identity (compat default when no wiring snapshot exists)."""
        return geometry_from_info(info, **kwargs)

    def __repr__(self) -> str:
        return (f"ArrayGeometry(board={self.board_rows}x{self.board_cols}, sensor={self.sensor_rows}x{self.sensor_cols}, "
                f"axis_swap={self.axis_swap}, unused_rows={list(self.unused_rows)}, unused_cols={list(self.unused_cols)})")


@dataclass(eq=False)
class LogicalObservation:
    """ZH: 一帧传感器逻辑观测：仅已接逻辑点参与统计、色标、报警与压力输入；unused 原始响应、坏点/坏线提示单独保留。
    EN: One-frame logical observation: only used logical points feed stats, colour scale, alarms and pressure inputs; unused raw responses and bad-point/line hints are kept separately."""

    geometry: ArrayGeometry
    board_codes: np.ndarray
    sensor_codes: np.ndarray
    sensor_quality: np.ndarray
    sensor_ohms: np.ndarray
    quality_counts: list
    stats: dict
    colormap_range: tuple
    unused_activity: dict
    line_summary: dict
    total_points: int
    valid_points: int
    bad_points: int

    def logical_flat(self) -> np.ndarray:
        """ZH: 逻辑行优先一维码副本（81 点，未接 63 格不在其中）。 EN: Flat row-major logical codes copy (81 points; the 63 unused cells are absent)."""
        return self.sensor_codes.reshape(-1).copy()

    def mean_ohms(self) -> float:
        """ZH: 有效逻辑点平均电阻；未接格不影响结果。 EN: Mean resistance over valid logical points; unused cells have no effect."""
        return float(self.stats.get("mean_ohm", float("nan")))

    def alarm_mask(self, lo: Optional[float] = None, hi: Optional[float] = None) -> np.ndarray:
        """ZH: 逻辑报警掩码；未接格不参与。 EN: Logical alarm mask; unused cells never participate."""
        return self.geometry.alarm_mask(self.board_codes.reshape(-1), lo, hi)

    def to_summary(self) -> dict:
        """ZH: JSON 安全摘要（不含大数组）。 EN: JSON-safe summary (no large arrays)."""
        return {
            "geometry": self.geometry.describe(),
            "total_points": int(self.total_points), "valid_points": int(self.valid_points),
            "bad_points": int(self.bad_points), "quality_counts": list(self.quality_counts),
            "stats": dict(self.stats), "colormap_range": [float(self.colormap_range[0]), float(self.colormap_range[1])],
            "unused_activity": dict(self.unused_activity), "line_summary": dict(self.line_summary),
            "unused_excluded": True,
        }


def board_axis_labels(geometry: ArrayGeometry) -> dict:
    """ZH: 板端行/列标签及映射到的传感器轴/线（只读诊断显示用；轴交换时行列标签方向随之互换）。 EN: Board row/col labels with mapped sensor axis/line (for read-only diagnostics; labels follow the swapped axis roles)."""
    rows = []
    row_axis = geometry.sensor_row_board_axis
    for i, v in enumerate(geometry.row_to_sensor, 1):
        used = v is not None
        sensor_label = None
        if used:
            sensor_label = ("C" if row_axis == "col" else "R") + str(v)
        rows.append({"board": i, "label": f"R{i}", "axis": "row", "used": used,
                     "state": STATE_MAPPED if used else STATE_UNUSED, "sensor": v,
                     "sensor_axis": row_axis if used else None, "sensor_label": sensor_label})
    cols = []
    col_axis = geometry.sensor_col_board_axis
    for i, v in enumerate(geometry.col_to_sensor, 1):
        used = v is not None
        sensor_label = None
        if used:
            sensor_label = ("C" if col_axis == "col" else "R") + str(v)
        cols.append({"board": i, "label": f"C{i}", "axis": "col", "used": used,
                     "state": STATE_MAPPED if used else STATE_UNUSED, "sensor": v,
                     "sensor_axis": col_axis if used else None, "sensor_label": sensor_label})
    return {"rows": rows, "cols": cols}


@dataclass(eq=False)
class BoardDiagnostic:
    """ZH: 板端 12x12 只读诊断快照：显示全部原始码/质量/电阻（含未接格），未接格标灰且不算坏点；本类不发送任何采集命令。
    EN: Read-only 12x12 board diagnostic snapshot: shows all raw codes/quality/resistance (including unused cells); unused cells are greyed and never count as bad points; this class sends no acquisition commands."""

    geometry: ArrayGeometry
    board_codes: np.ndarray
    quality: np.ndarray
    ohm: np.ndarray
    used_mask: np.ndarray
    unused_mask: np.ndarray
    sensor_row_map: np.ndarray
    sensor_col_map: np.ndarray
    row_labels: list
    col_labels: list
    unused_activity: dict
    logical_stats: dict
    row_count: int
    col_count: int
    read_only: bool = True
    coordinate_system: str = COORDINATE_SYSTEM_BOARD

    @classmethod
    def from_geometry(cls, geometry: ArrayGeometry, raw_codes) -> "BoardDiagnostic":
        """ZH: 由几何与一帧原始码构造诊断快照（只读副本）。 EN: Build a diagnostic snapshot from geometry and one raw frame (read-only copies)."""
        flat = geometry._board_flat(raw_codes).astype(np.uint16, copy=True)
        board = flat.reshape(geometry.board_rows, geometry.board_cols)
        quality = r16.quality_codes(board).astype(np.uint8, copy=True)
        ohm = r16.decode_codes(board).astype(np.float64, copy=True)
        used_mask = geometry.board_used_mask()
        unused_mask = ~used_mask
        sr_map = np.zeros((geometry.board_rows, geometry.board_cols), dtype=np.int16)
        sc_map = np.zeros((geometry.board_rows, geometry.board_cols), dtype=np.int16)
        for r in range(geometry.board_rows):
            for c in range(geometry.board_cols):
                if used_mask[r, c]:
                    s = int(geometry._d["reverse"][r * geometry.board_cols + c])
                    sr_map[r, c] = s // geometry.sensor_cols + 1
                    sc_map[r, c] = s % geometry.sensor_cols + 1
        labels = board_axis_labels(geometry)
        return cls(geometry=geometry, board_codes=board, quality=quality, ohm=ohm,
                   used_mask=used_mask, unused_mask=unused_mask, sensor_row_map=sr_map,
                   sensor_col_map=sc_map, row_labels=labels["rows"], col_labels=labels["cols"],
                   unused_activity=geometry.unused_activity(flat),
                   logical_stats=geometry.logical_stats(flat),
                   row_count=geometry.board_rows, col_count=geometry.board_cols)

    def cell(self, board_row: int, board_col: int, *, one_based: bool = True) -> dict:
        """ZH: 单个板端格诊断信息（原始码/质量/单位/是否已接/传感器坐标/复查建议）。 EN: Diagnostic info for one board cell (raw code/quality/ohm/used/sensor coordinate/review hint)."""
        r = int(board_row) - 1 if one_based else int(board_row)
        c = int(board_col) - 1 if one_based else int(board_col)
        if not (0 <= r < self.row_count and 0 <= c < self.col_count):
            raise IndexError(f"board cell ({board_row}, {board_col}) outside {self.row_count}x{self.col_count}")
        code = int(self.board_codes[r, c])
        qid = int(self.quality[r, c])
        qname = r16.QUALITY_CODES[qid] if 0 <= qid < len(r16.QUALITY_CODES) else "invalid"
        used = bool(self.used_mask[r, c])
        ohm_val = float(self.ohm[r, c])
        sr = int(self.sensor_row_map[r, c]) if used else None
        sc = int(self.sensor_col_map[r, c]) if used else None
        active = qname == "ok"
        if used:
            status = CELL_USED_OK if qid == 0 else CELL_USED_BAD
            note = "" if qid == 0 else "bad point stays logical (keeps coordinate and quality)"
        else:
            status = CELL_UNUSED_ACTIVE if active else CELL_UNUSED
            note = ("unused: valid/decodable raw response only suggests reviewing the wiring; never auto-rebinds" if active
                    else "unused: confirmed unconnected; excluded from logical stats")
        return {
            "board_row": r + 1, "board_col": c + 1,
            "board_label": f"R{r + 1}/C{c + 1}",
            "raw_row_label": self.row_labels[r]["label"] if r < len(self.row_labels) else f"R{r + 1}",
            "raw_col_label": self.col_labels[c]["label"] if c < len(self.col_labels) else f"C{c + 1}",
            "code": code, "display": str(code), "quality": qname, "quality_id": qid,
            "ohm": ohm_val if math.isfinite(ohm_val) else None,
            "used": used, "unused": not used, "bad": bool(used and qid != 0),
            "active_response": active,
            "status": status, "review_suggested": bool((not used) and active),
            "sensor_row": sr, "sensor_col": sc,
            "sensor_label": (f"R{sr}/C{sc}" if sr is not None else None),
            "note": note,
        }

    def cells(self) -> list:
        """ZH: 全部板端格（行优先）诊断信息列表。 EN: All board cells (row-major) as diagnostic dicts."""
        return [self.cell(r + 1, c + 1) for r in range(self.row_count) for c in range(self.col_count)]

    def rows(self) -> list:
        """ZH: 按行的诊断信息二维列表。 EN: Row-major 2D list of diagnostic dicts."""
        return [[self.cell(r + 1, c + 1) for c in range(self.col_count)] for r in range(self.row_count)]

    def status_matrix(self) -> list:
        """ZH: 状态矩阵（used_ok/used_bad/unused/unused_active），供诊断页灰显与测试断言。 EN: Status matrix (used_ok/used_bad/unused/unused_active) for grey display and assertions."""
        return [[self.cell(r + 1, c + 1)["status"] for c in range(self.col_count)] for r in range(self.row_count)]

    def summary(self) -> dict:
        """ZH: 诊断计数摘要：板端点数、逻辑点数、未接数、逻辑坏点、未接异常响应与坏线提示。 EN: Diagnostic count summary: board/logical/unused points, logical bad points, unused activity and bad-line hints."""
        cells = self.cells()
        return {
            "board_rows": self.row_count, "board_cols": self.col_count,
            "board_points": self.row_count * self.col_count,
            "sensor_rows": self.geometry.sensor_rows, "sensor_cols": self.geometry.sensor_cols,
            "logical_points": self.geometry.sensor_points,
            "used_cells": int(self.used_mask.sum()), "unused_cells": int(self.unused_mask.sum()),
            "logical_ok": int(self.logical_stats.get("valid", 0)),
            "logical_bad": int(self.logical_stats.get("bad", 0)),
            "unused_ok_count": int(self.unused_activity.get("unused_ok_count", 0)),
            "unused_non_invalid_count": int(self.unused_activity.get("unused_non_invalid_count", 0)),
            "review_suggested": bool(self.unused_activity.get("review_suggested", False)),
            "bad_sensor_rows": self.geometry.line_quality_summary(self.board_codes.reshape(-1))["bad_sensor_rows"],
            "bad_sensor_cols": self.geometry.line_quality_summary(self.board_codes.reshape(-1))["bad_sensor_cols"],
            "read_only": True, "coordinate_system": self.coordinate_system,
            "unused_never_bad": True,
            "cell_status_count": len(cells),
        }

    def to_dict(self) -> dict:
        """ZH: JSON 安全诊断快照（含全部格子、状态矩阵、摘要、几何快照）。 EN: JSON-safe diagnostic snapshot (all cells, status matrix, summary, geometry snapshot)."""
        return {
            "schema": "arrayreader.board_diagnostic.v1",
            "read_only": True, "coordinate_system": self.coordinate_system,
            "geometry": self.geometry.to_snapshot(),
            "row_labels": [dict(x) for x in self.row_labels],
            "col_labels": [dict(x) for x in self.col_labels],
            "summary": self.summary(),
            "unused_activity": dict(self.unused_activity),
            "logical_stats": dict(self.logical_stats),
            "status_matrix": self.status_matrix(),
            "cells": self.cells(),
            "note": "read-only board diagnostic; unused cells are greyed and are NOT bad points; no START/STOP or mapping change is issued",
        }


@dataclass(frozen=True, eq=False)
class SensorView:
    """ZH: 显示/导出裁剪视图：只隐藏选中的传感器行列，被隐藏的线仍属于网络并保持 mapped；绝不把隐藏线标成未接。
    EN: Display/export crop view: hides selected sensor rows/cols only; hidden lines stay part of the network and remain mapped, never marked unused."""

    geometry: ArrayGeometry
    row_start: int = 1
    row_end: int = 0
    col_start: int = 1
    col_end: int = 0
    label: str = ""
    kind: str = "view_crop"
    schema: str = VIEW_SCHEMA

    def __post_init__(self):
        g = self.geometry
        rs = 1 if self.row_start is None else int(self.row_start)
        re_ = g.sensor_rows if self.row_end in (None, 0) else int(self.row_end)
        cs = 1 if self.col_start is None else int(self.col_start)
        ce = g.sensor_cols if self.col_end in (None, 0) else int(self.col_end)
        if not (1 <= rs <= re_ <= g.sensor_rows):
            raise ValueError(f"row view range {rs}..{re_} outside 1..{g.sensor_rows}")
        if not (1 <= cs <= ce <= g.sensor_cols):
            raise ValueError(f"col view range {cs}..{ce} outside 1..{g.sensor_cols}")
        object.__setattr__(self, "row_start", rs)
        object.__setattr__(self, "row_end", re_)
        object.__setattr__(self, "col_start", cs)
        object.__setattr__(self, "col_end", ce)

    @property
    def visible_rows(self) -> tuple:
        """ZH: 可见传感器行（一基）。 EN: Visible 1-based sensor rows."""
        return tuple(range(self.row_start, self.row_end + 1))

    @property
    def visible_cols(self) -> tuple:
        """ZH: 可见传感器列（一基）。 EN: Visible 1-based sensor cols."""
        return tuple(range(self.col_start, self.col_end + 1))

    @property
    def hidden_rows(self) -> tuple:
        """ZH: 被裁剪隐藏的传感器行（仍在网络中，不是未接）。 EN: Sensor rows hidden by the crop (still in the network, not unused)."""
        return tuple(i for i in range(1, self.geometry.sensor_rows + 1) if not (self.row_start <= i <= self.row_end))

    @property
    def hidden_cols(self) -> tuple:
        """ZH: 被裁剪隐藏的传感器列（仍在网络中，不是未接）。 EN: Sensor cols hidden by the crop (still in the network, not unused)."""
        return tuple(j for j in range(1, self.geometry.sensor_cols + 1) if not (self.col_start <= j <= self.col_end))

    @property
    def visible_points(self) -> int:
        """ZH: 视图内测点数。 EN: Number of points inside the view."""
        return len(self.visible_rows) * len(self.visible_cols)

    @property
    def network_points(self) -> int:
        """ZH: 整个传感器网络测点数（隐藏线仍计入）；与未接无关。 EN: Whole sensor network point count (hidden lines included); unrelated to unused channels."""
        return self.geometry.sensor_points

    @property
    def hidden_lines_are_unused(self) -> bool:
        """ZH: 恒为 False：裁剪切线不是未接。 EN: Always False: cropped-out lines are never unused."""
        return False

    def to_sensor(self, raw_codes) -> np.ndarray:
        """ZH: 原始板端码 → 裁剪后的传感器逻辑矩阵（仅可见行列）。 EN: Raw board codes -> cropped sensor logical matrix (visible rows/cols only)."""
        full = self.geometry.to_sensor(raw_codes)
        return full[self.row_start - 1:self.row_end, self.col_start - 1:self.col_end].copy()

    def to_sensor_full(self, raw_codes) -> np.ndarray:
        """ZH: 不裁剪的完整传感器逻辑矩阵（用于强调隐藏线仍完整存在）。 EN: Full uncropped sensor logical matrix (shows hidden lines still exist)."""
        return self.geometry.to_sensor(raw_codes)

    def sensor_status(self, sensor_row: int, sensor_col: int, *, one_based: bool = True) -> str:
        """ZH: 传感器格状态：visible 或 hidden（绝不会返回 unused；未接是几何层属性）。 EN: Sensor cell status: visible or hidden (never unused; unused is a geometry property)."""
        r = int(sensor_row) - 1 if one_based else int(sensor_row)
        c = int(sensor_col) - 1 if one_based else int(sensor_col)
        if not (0 <= r < self.geometry.sensor_rows and 0 <= c < self.geometry.sensor_cols):
            raise IndexError("sensor cell outside full sensor geometry")
        if self.row_start - 1 <= r <= self.row_end - 1 and self.col_start - 1 <= c <= self.col_end - 1:
            return VIEW_VISIBLE
        return VIEW_HIDDEN

    def to_snapshot(self) -> dict:
        """ZH: 裁剪视图快照：显式标出隐藏行列仍在网络内、未接清单来自几何而非裁剪。 EN: Crop-view snapshot: explicitly states hidden lines remain in the network and unused channels come from geometry, not cropping."""
        return {
            "schema": VIEW_SCHEMA, "kind": self.kind, "label": self.label,
            "full_sensor_rows": self.geometry.sensor_rows, "full_sensor_cols": self.geometry.sensor_cols,
            "visible_rows_1based": list(self.visible_rows), "visible_cols_1based": list(self.visible_cols),
            "hidden_rows_1based": list(self.hidden_rows), "hidden_cols_1based": list(self.hidden_cols),
            "hidden_lines_are_unused": False,
            "network_points": self.network_points, "visible_points": self.visible_points,
            "unused_points": self.geometry.unused_points,
            "unused_board_rows": list(self.geometry.unused_rows),
            "unused_board_cols": list(self.geometry.unused_cols),
            "basis_fingerprint": self.geometry.fingerprint,
            "note": "crop hides rows/cols for display/export only; hidden lines remain part of the network and are never unused; bad points are never cropped automatically",
        }

    def describe(self) -> dict:
        """ZH: 视图摘要。 EN: View summary."""
        return {
            "kind": self.kind, "label": self.label,
            "visible": f"R{self.row_start}-{self.row_end} x C{self.col_start}-{self.col_end}",
            "visible_rows": list(self.visible_rows), "visible_cols": list(self.visible_cols),
            "hidden_rows": list(self.hidden_rows), "hidden_cols": list(self.hidden_cols),
            "visible_points": self.visible_points, "network_points": self.network_points,
            "unused_points": self.geometry.unused_points,
            "hidden_lines_are_unused": False,
        }


# ---------------------------------------------------------------------------
# Gesture guidance | ZH: 手势指引（按实际跨过的传感器线数）
# ---------------------------------------------------------------------------
def _normalize_motion_axis(motion_axis) -> str:
    """ZH: 归一化手势运动轴：horizontal（横划跨列）/ vertical（竖划跨行）。 EN: Normalise gesture motion axis: horizontal (crosses columns) or vertical (crosses rows)."""
    text = str(motion_axis or "").strip().lower()
    if text in ("horizontal", "h", "x", "col", "cols", "column", "columns", "row_swipe", "横", "横划"):
        return "horizontal"
    if text in ("vertical", "v", "y", "row", "rows", "col_swipe", "纵", "竖", "竖划"):
        return "vertical"
    raise ValueError(f"unknown motion axis {motion_axis!r}; use horizontal or vertical")


def gesture_crossed_lines(geometry: ArrayGeometry, motion_axis) -> int:
    """ZH: 一次划动实际跨过的传感器线数：横划=sensor_cols，竖划=sensor_rows（9x9 为 9，不是板端 12；轴交换后仍按传感器物理线数）。 EN: Sensor lines actually crossed by one swipe: horizontal = sensor_cols, vertical = sensor_rows (9 for 9x9, not 12 board channels; still sensor physical lines after an axis swap)."""
    axis = _normalize_motion_axis(motion_axis)
    return int(geometry.sensor_cols if axis == "horizontal" else geometry.sensor_rows)


def gesture_axis_channels(geometry: ArrayGeometry, motion_axis) -> list:
    """ZH: 一次划动按顺序跨过的板端通道（已接传感器顺序 → 板端一基通道）；说明 12 板上的 9 根实际接线。 EN: Board channels crossed in order by one swipe (sensor order -> 1-based board channel); shows the 9 actually wired lines on a 12-channel board."""
    axis = _normalize_motion_axis(motion_axis)
    if axis == "horizontal":
        channels = geometry.sensor_col_to_board
        board_axis = geometry.sensor_col_board_axis
        sensor_axis = "col"
    else:
        channels = geometry.sensor_row_to_board
        board_axis = geometry.sensor_row_board_axis
        sensor_axis = "row"
    return [{"sensor_line": i + 1, "sensor_axis": sensor_axis, "board_channel": int(ch), "board_axis": board_axis}
            for i, ch in enumerate(channels)]


def gesture_target_seconds(geometry: ArrayGeometry, motion_axis, rate_hz, config=None):
    """ZH: 单次划动建议时长 = ceil(max(2s, 4 × 实际跨过的传感器线数 / 有效实收整帧率))；优先复用 wiring_gesture 的同一纯函数，缺失时同样公式。 EN: Suggested single-swipe duration = ceil(max(2 s, 4 x actually crossed sensor lines / effective received full-frame rate)); reuses wiring_gesture's pure function when available, same formula otherwise."""
    lines = gesture_crossed_lines(geometry, motion_axis)
    try:
        from . import wiring_gesture as _wg
        return _wg.recommended_swipe_seconds(lines, rate_hz, config)
    except Exception:
        pass
    try:
        rate = float(rate_hz)
    except Exception:
        return None
    if not math.isfinite(rate) or rate <= 0:
        return None
    frames_per_line = float(getattr(config, "frames_per_line", 4.0)) if config is not None else 4.0
    min_seconds = float(getattr(config, "min_swipe_seconds", 2.0)) if config is not None else 2.0
    return int(math.ceil(max(min_seconds, frames_per_line * lines / rate)))


def gesture_check_seconds(geometry: ArrayGeometry, rate_hz, config=None):
    """ZH: 非对称 L 形核对（覆盖传感器全部行+列线）建议时长；复用 wiring_gesture。 EN: Suggested duration for the asymmetric L-shaped check covering all sensor rows + cols; reuses wiring_gesture."""
    try:
        from . import wiring_gesture as _wg
        return _wg.recommended_check_seconds(geometry.sensor_rows, geometry.sensor_cols, rate_hz, config)
    except Exception:
        pass
    try:
        rate = float(rate_hz)
    except Exception:
        return None
    if not math.isfinite(rate) or rate <= 0:
        return None
    frames_per_line = float(getattr(config, "frames_per_line", 4.0)) if config is not None else 4.0
    min_seconds = float(getattr(config, "min_swipe_seconds", 2.0)) if config is not None else 2.0
    return int(math.ceil(max(min_seconds, frames_per_line * (geometry.sensor_rows + geometry.sensor_cols) / rate)))


def gesture_guidance(geometry: ArrayGeometry, rate_hz, config=None) -> dict:
    """ZH: 手势指引汇总（时长基于实际跨线数与实收帧率；不改帧率、不等价于采集提速）。 EN: Gesture guidance summary (durations use actually crossed lines and effective received rate; never changes rate or implies faster transport)."""
    h_lines = gesture_crossed_lines(geometry, "horizontal")
    v_lines = gesture_crossed_lines(geometry, "vertical")
    return {
        "rate_hz": rate_hz,
        "horizontal": {"crossed_lines": h_lines, "sensor_axis": "col",
                       "board_axis": geometry.sensor_col_board_axis,
                       "board_channels": [x["board_channel"] for x in gesture_axis_channels(geometry, "horizontal")],
                       "target_seconds": gesture_target_seconds(geometry, "horizontal", rate_hz, config)},
        "vertical": {"crossed_lines": v_lines, "sensor_axis": "row",
                     "board_axis": geometry.sensor_row_board_axis,
                     "board_channels": [x["board_channel"] for x in gesture_axis_channels(geometry, "vertical")],
                     "target_seconds": gesture_target_seconds(geometry, "vertical", rate_hz, config)},
        "check_target_seconds": gesture_check_seconds(geometry, rate_hz, config),
        "formula": "ceil(max(min_swipe_seconds, frames_per_line * crossed_lines / received_hz))",
        "basis": "actually crossed sensor lines (sensor dimensions after mapping), not the 12 board channels",
        "rate_changed": False,
        "note": "timing guidance only; raw frames stay 12x12/288 B payload/306 B wire frame and the configured frame rate is unchanged",
    }


# ---------------------------------------------------------------------------
# CSV helpers | ZH: CSV 导出辅助（与 csv_export 的映射快照/列计数保持一致）
# ---------------------------------------------------------------------------
def _normalize_coordinate_space(coordinate_space) -> str:
    """ZH: 归一化导出坐标空间：sensor（逻辑 9x9 默认）或 board_diagnostic（板端 12x12 只读诊断）。 EN: Normalise export coordinate space: sensor (logical 9x9 default) or board_diagnostic (raw 12x12 read-only diagnostic)."""
    text = str(coordinate_space or "sensor").strip().lower().replace("-", "_")
    if text in ("sensor", "sensor_coordinate", "sensor_coordinates", "logical", "logical_sensor"):
        return "sensor"
    if text in ("board", "board_diagnostic", "board_raw", "boardraw", "raw", "raw_board", "diagnostic"):
        return "board_diagnostic"
    raise ValueError(f"unknown coordinate space {coordinate_space!r}; use 'sensor' or 'board'")


def csv_column_plan(geometry: ArrayGeometry, coordinate_space="sensor", *, include_unwrapped: bool = False,
                    measure: str = "ohm") -> dict:
    """ZH: 估算 CSV 宽表列数：传感器坐标 9x9 = 81 点列 + 5 公共列 = 86；板端诊断 12x12 = 144 点列 + 5 公共列 = 149。 EN: CSV wide-table column plan: sensor 9x9 = 81 point columns + 5 common = 86; board diagnostic 12x12 = 144 + 5 = 149."""
    space = _normalize_coordinate_space(coordinate_space)
    common = len(COMMON_EXPORT_COLUMNS) + (1 if include_unwrapped else 0)
    if space == "sensor":
        rows, cols = geometry.sensor_rows, geometry.sensor_cols
        point_columns = geometry.sensor_points
        unused_excluded = True
        mapping_applied = True
        coordinate_system = COORDINATE_SYSTEM_SENSOR
    else:
        rows, cols = geometry.board_rows, geometry.board_cols
        point_columns = geometry.board_points
        unused_excluded = False
        mapping_applied = False
        coordinate_system = COORDINATE_SYSTEM_BOARD
    measure_cols = 1 if measure else 0
    total_point_cols = point_columns * measure_cols
    return {
        "coordinate_space": space, "coordinate_system": coordinate_system,
        "rows": int(rows), "cols": int(cols),
        "common_columns": int(common), "common_column_names": list(COMMON_EXPORT_COLUMNS),
        "point_columns": int(total_point_cols), "points": int(point_columns),
        "total_columns": int(common + total_point_cols),
        "unused_excluded": bool(unused_excluded), "mapping_applied": bool(mapping_applied),
        "logical_points": geometry.sensor_points, "board_points": geometry.board_points,
        "unused_points": geometry.unused_points,
        "raw_wire_bytes": 16 + 2 * geometry.board_points + 2,
        "mapping_snapshot": geometry.to_snapshot(),
        "note": ("sensor coordinate export: unused board channels are excluded; bad logical points stay in place with blank ohm and a quality enum"
                 if space == "sensor" else
                 "board diagnostic export: all raw board cells including unused ones are exported as readings; unused cells are not sensor bad points"),
    }


def csv_point_columns(geometry: ArrayGeometry, coordinate_space="sensor", *, measure: str = "ohm") -> list:
    """ZH: 按行优先给出宽表点列名（R01C01_ohm…），坐标宽度与 csv_export.coord_width 一致（至少两位）。 EN: Row-major wide point column names (R01C01_ohm...), coordinate width matching csv_export.coord_width (at least two digits)."""
    space = _normalize_coordinate_space(coordinate_space)
    if space == "sensor":
        rows, cols = geometry.sensor_rows, geometry.sensor_cols
    else:
        rows, cols = geometry.board_rows, geometry.board_cols
    width = max(2, len(str(max(int(rows), int(cols), 1))))
    suffix = f"_{measure}" if measure else ""
    return [f"R{r + 1:0{width}d}C{c + 1:0{width}d}{suffix}" for r in range(rows) for c in range(cols)]


def csv_expected_columns(geometry: ArrayGeometry, coordinate_space="sensor", *, include_unwrapped: bool = False,
                         measure: str = "ohm") -> list:
    """ZH: 完整宽表表头列（公共帧键 + 点列）；用于与 csv_export 实际表头逐列核对。 EN: Full wide-table header columns (frame keys + point columns); used to verify csv_export headers column by column."""
    common = list(COMMON_EXPORT_COLUMNS) + (["device_us_unwrapped"] if include_unwrapped else [])
    return common + csv_point_columns(geometry, coordinate_space, measure=measure)


def csv_point_board_flat(geometry: ArrayGeometry, row0: int, col0: int, coordinate_space="sensor") -> int:
    """ZH: 导出行列（0 基，输出坐标）→ 板端原始帧一维索引；用于 CSV/趋势/选点对齐。 EN: Export 0-based output (row, col) -> flat raw board frame index; aligns CSV/trend/selection."""
    r, c = int(row0), int(col0)
    space = _normalize_coordinate_space(coordinate_space)
    if space == "sensor":
        if not (0 <= r < geometry.sensor_rows and 0 <= c < geometry.sensor_cols):
            raise IndexError(f"output point ({row0}, {col0}) outside sensor {geometry.sensor_rows}x{geometry.sensor_cols}")
        return int(geometry._d["forward"][r * geometry.sensor_cols + c])
    if not (0 <= r < geometry.board_rows and 0 <= c < geometry.board_cols):
        raise IndexError(f"output point ({row0}, {col0}) outside board {geometry.board_rows}x{geometry.board_cols}")
    return r * geometry.board_cols + c


def csv_selection_kwargs(geometry: ArrayGeometry, coordinate_space="sensor") -> dict:
    """ZH: 生成 csv_export.Selection 的坐标/映射参数：默认 sensor 输出 9x9=81 点/86 列；显式 board 为只读诊断 12x12/149 列。 EN: Build csv_export.Selection coordinate/mapping kwargs: default sensor gives 9x9=81 points/86 columns; explicit board gives read-only diagnostic 12x12/149 columns."""
    space = _normalize_coordinate_space(coordinate_space)
    return {"coordinate_space": ("sensor" if space == "sensor" else "board"),
            "mapping": geometry.to_snapshot()}


def csv_export_metadata(geometry: ArrayGeometry, coordinate_space="sensor") -> dict:
    """ZH: 可并入导出/档案元数据的坐标说明（坐标系、映射快照与指纹、点列数、未接语义）。 EN: Coordinate metadata suitable for export/profile metadata (coordinate system, mapping snapshot + fingerprint, point/column counts, unused semantics)."""
    plan = csv_column_plan(geometry, coordinate_space)
    return {
        "coordinate_system": plan["coordinate_system"],
        "coordinate_space": plan["coordinate_space"],
        "mapping_applied": plan["mapping_applied"],
        "raw_geometry": {"rows": geometry.board_rows, "cols": geometry.board_cols},
        "output_geometry": {"rows": plan["rows"], "cols": plan["cols"]},
        "point_columns": plan["point_columns"], "total_columns": plan["total_columns"],
        "unused_board_rows_1based": list(geometry.unused_rows),
        "unused_board_cols_1based": list(geometry.unused_cols),
        "unused_points": geometry.unused_points,
        "unused_semantics": dict(UNUSED_SEMANTICS),
        "mapping_snapshot": geometry.to_snapshot(),
        "mapping_fingerprint": geometry.fingerprint,
        "raw_frame": {"payload_bytes": 2 * geometry.board_points,
                      "wire_bytes": 16 + 2 * geometry.board_points + 2,
                      "rows": geometry.board_rows, "cols": geometry.board_cols},
        "note": "CSV/trend/selection use the same adapter; REV frames are already logical and never transposed again",
    }


def attach_export_mapping(source, geometry: ArrayGeometry):
    """ZH: 给已有记录/合成源挂上 export_mapping 快照（csv_export.resolve_export_mapping 会优先读取）；返回同一 source。 EN: Attach an export_mapping snapshot to an existing record/synthetic source (csv_export.resolve_export_mapping reads it first); returns the same source."""
    try:
        setattr(source, "export_mapping", geometry.to_snapshot())
    except Exception:
        pass
    return source


# ---------------------------------------------------------------------------
# Adapters: INFO / records / wiring | ZH: 适配入口
# ---------------------------------------------------------------------------
def geometry_from_info(info, *, source: str = "identity") -> ArrayGeometry:
    """ZH: 当前 INFO 的全尺寸恒等几何（旧记录/旧模板；无映射时的兼容默认）。 EN: Full-size identity geometry for current INFO (legacy records/templates; compat default when no mapping exists)."""
    if info is None:
        raise GeometryError("board_geometry_unknown", "INFO is required to derive the legacy identity geometry")
    rows, cols = _int_or_none(getattr(info, "rows", None)), _int_or_none(getattr(info, "cols", None))
    if not rows or not cols or rows <= 0 or cols <= 0:
        raise GeometryError("board_geometry_unknown", "INFO does not declare a valid rows x cols geometry")
    return ArrayGeometry.identity(rows, cols, info=info, source=source)


def geometry_for_board(info, mapping=None, *, expected_sensor=None, require_axis_swap_confirmed: bool = True) -> ArrayGeometry:
    """ZH: 主窗口统一入口：板卡 INFO + 已应用映射快照（可为 None）→ 几何；映射存在但无效/不完整会抛 GeometryError，不静默回退。 EN: Main-window entry: board INFO + applied mapping snapshot (may be None) -> geometry; invalid/incomplete mappings raise GeometryError instead of silently falling back."""
    if mapping is None or mapping == {} or mapping == "":
        return geometry_from_info(info)
    geo = validate_geometry_spec(mapping, info=info, expected_sensor=expected_sensor,
                                 require_axis_swap_confirmed=require_axis_swap_confirmed)
    if info is not None and (geo.board_rows, geo.board_cols) != (int(info.rows), int(info.cols)):
        raise GeometryError("board_geometry_mismatch", "mapping board geometry does not match current INFO")
    return geo


def geometry_for_sensor(info, sensor_rows: int, sensor_cols: int, mapping=None, *,
                        require_axis_swap_confirmed: bool = True) -> ArrayGeometry:
    """ZH: 样片尺寸 + 映射（空映射时仅当样片等于板端尺寸才得到恒等几何；9x9 必须提供映射）。 EN: Sensor size + mapping (empty mapping yields identity only when sensor equals board size; 9x9 requires a mapping)."""
    if mapping is None or mapping == {} or mapping == "":
        if info is None:
            raise GeometryError("board_geometry_unknown", "INFO or board dimensions are required")
        if (int(sensor_rows), int(sensor_cols)) != (int(info.rows), int(info.cols)):
            raise GeometryError("missing_sensor_line", "sensor size differs from the board size but no mapping snapshot was provided",
                                correction="configure row/col wiring for the small array before applying the sensor profile")
        return geometry_from_info(info)
    return validate_geometry_spec(mapping, info=info, expected_sensor=(int(sensor_rows), int(sensor_cols)),
                                  require_axis_swap_confirmed=require_axis_swap_confirmed)


def _extract_manifest_mapping(manifest: Mapping) -> Optional[dict]:
    """ZH: 从记录 manifest 取接线/映射快照：wiring 优先，其次 components/sensor_context 等，兼容旧档（无映射）。 EN: Extract the wiring/mapping snapshot from a record manifest: wiring first, then components/sensor_context etc.; legacy manifests yield None."""
    if not isinstance(manifest, Mapping):
        return None
    for key in ("wiring", "mapping_snapshot", "mapping", "wiring_map", "sensor_context", "export_sensor_context"):
        value = manifest.get(key)
        if isinstance(value, Mapping) and _looks_like_mapping_doc(value):
            return dict(value)
        if isinstance(value, Mapping) and isinstance(value.get("mapping"), Mapping) and _looks_like_mapping_doc(value["mapping"]):
            return dict(value["mapping"])
    comp = manifest.get("components")
    if isinstance(comp, Mapping):
        for key in ("wiring", "mapping_snapshot", "mapping", "sensor_context", "wiring_map"):
            value = comp.get(key)
            if isinstance(value, Mapping) and _looks_like_mapping_doc(value):
                return dict(value)
            if isinstance(value, Mapping) and isinstance(value.get("mapping"), Mapping) and _looks_like_mapping_doc(value["mapping"]):
                return dict(value["mapping"])
    return None


def geometry_from_manifest(manifest: Mapping, *, info=None, allow_invalid_fallback: bool = False) -> ArrayGeometry:
    """ZH: 从记录 manifest 恢复几何：有接线快照则按快照瞬时恢复（回放不依赖当前预设），无快照的旧记录按 INFO 全尺寸恒等；快照损坏默认抛错。 EN: Restore geometry from a record manifest: a wiring snapshot restores instantly (replay needs no current preset); legacy records without a snapshot use INFO full-size identity; corrupt snapshots raise unless fallback requested."""
    manifest = dict(manifest or {})
    board_rows = board_cols = None
    info_by_role = manifest.get("info_by_role")
    if isinstance(info_by_role, Mapping) and info_by_role:
        first = None
        for key in ("1", 1, "2", 2):
            if key in info_by_role and isinstance(info_by_role[key], Mapping):
                first = info_by_role[key]
                break
        if first is None:
            first = next(iter(info_by_role.values()))
        if isinstance(first, Mapping):
            board_rows = _int_or_none(first.get("rows"))
            board_cols = _int_or_none(first.get("cols"))
    if info is not None:
        board_rows = _int_or_none(getattr(info, "rows", None)) or board_rows
        board_cols = _int_or_none(getattr(info, "cols", None)) or board_cols
    mapping = _extract_manifest_mapping(manifest)
    if mapping is None:
        meta = {}
        board_manifest = manifest.get("board") if isinstance(manifest.get("board"), Mapping) else {}
        for key in ("model", "map_id", "board_id", "uid_hex", "hw_revision", "revision"):
            if board_manifest.get(key) is not None:
                meta[key if key != "revision" else "hw_revision"] = board_manifest[key]
        rows = board_rows
        cols = board_cols
        if rows is None or cols is None:
            raise GeometryError("board_geometry_unknown", "manifest has no info_by_role geometry and no wiring snapshot")
        return ArrayGeometry.identity(rows, cols, info=info, board=meta, source="legacy_identity")
    board_manifest = manifest.get("board") if isinstance(manifest.get("board"), Mapping) else {}
    spec = dict(mapping)
    if info is None and board_manifest:
        spec.setdefault("board", {})
        if isinstance(spec["board"], Mapping):
            bm = dict(spec["board"])
            for key, target in (("model", "model"), ("map_id", "map_id"), ("board_id", "board_id"),
                                ("uid_hex", "uid_hex"), ("hw_revision", "hw_revision"), ("revision", "hw_revision")):
                if bm.get(target) is None and board_manifest.get(key) is not None:
                    bm[target] = board_manifest.get(key)
            spec["board"] = bm
    try:
        geo = validate_geometry_spec(spec, info=info, board_rows=board_rows, board_cols=board_cols)
        model_spec = _pick_int((spec.get("board") or {}).get("model") if isinstance(spec.get("board"), Mapping) else None, spec.get("model"))
        model_manifest = _pick_int(board_manifest.get("model"))
        if model_spec is not None and model_manifest is not None and model_spec != model_manifest:
            raise GeometryError("board_role_mismatch", "record wiring snapshot board model does not match manifest board model")
        return geo
    except GeometryError:
        if allow_invalid_fallback and board_rows and board_cols:
            return ArrayGeometry.identity(board_rows, board_cols, info=info, source="legacy_identity_fallback")
        raise


def geometry_for_record(record, *, allow_invalid_fallback: bool = False) -> ArrayGeometry:
    """ZH: 记录对象/目录/路径/manifest → 几何（用于回放与旧档）。 EN: Recording object/directory/path/manifest -> geometry (for replay and legacy records)."""
    if isinstance(record, Mapping):
        return geometry_from_manifest(record, allow_invalid_fallback=allow_invalid_fallback)
    manifest = getattr(record, "manifest", None)
    if isinstance(manifest, Mapping):
        return geometry_from_manifest(manifest, allow_invalid_fallback=allow_invalid_fallback)
    from pathlib import Path
    path = Path(record)
    if path.is_file():
        path = path.parent
    manifest_path = path / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise GeometryError("board_geometry_unknown", f"cannot read recording manifest: {exc}")
    return geometry_from_manifest(manifest, allow_invalid_fallback=allow_invalid_fallback)


def _wiring_map_attr_spec(obj) -> Optional[dict]:
    """ZH: 兼容仅有 0 基属性的 WiringMap 对象（无 snapshot/to_dict 时）：转为一基快照规格。 EN: Compatibility for a WiringMap object exposing only 0-based attributes (no snapshot/to_dict): convert to a 1-based spec."""
    try:
        br = int(getattr(obj, "board_rows"))
        bc = int(getattr(obj, "board_cols"))
        sr = int(getattr(obj, "sensor_rows"))
        sc = int(getattr(obj, "sensor_cols"))
    except Exception:
        return None
    def _one_based(seq):
        out = []
        for v in seq:
            if v is None or (isinstance(v, (int, np.integer)) and int(v) < 0):
                out.append(None)
            else:
                out.append(int(v) + 1)
        return out
    try:
        r2s = _one_based(list(getattr(obj, "row_to_sensor")))
        c2s = _one_based(list(getattr(obj, "col_to_sensor")))
    except Exception:
        return None
    spec = {"board_rows": br, "board_cols": bc, "sensor_rows": sr, "sensor_cols": sc,
            "axis_swap": bool(getattr(obj, "axis_swap", False)), "row_to_sensor": r2s, "col_to_sensor": c2s}
    for attr, key in (("unused_rows", "unused_board_rows"), ("unused_cols", "unused_board_cols")):
        seq = getattr(obj, attr, None)
        if seq is not None:
            try:
                spec[key] = [int(v) + 1 for v in seq]
            except Exception:
                pass
    try:
        spec["mapping_version"] = getattr(obj, "mapping_version", MAPPING_VERSION)
    except Exception:
        pass
    for attr in ("mapping_id", "name", "direction"):
        val = getattr(obj, attr, None)
        if val is not None:
            spec[attr] = val
    return spec


def geometry_from_wiring_map(obj, *, info=None, board_rows=None, board_cols=None, expected_sensor=None,
                             require_axis_swap_confirmed: bool = True,
                             source: Optional[str] = None) -> ArrayGeometry:
    """ZH: 接线映射适配（惰性导入 wiring_map；优先使用对象 snapshot()/to_dict()；缺失函数时仍接受字典或 0 基属性对象）。 EN: Wiring-map adapter (lazy wiring_map import; prefers snapshot()/to_dict(); still accepts dicts or 0-based-attribute objects when the module is absent)."""
    spec = None
    try:
        from . import wiring_map as _wm
    except Exception:
        _wm = None
    if _wm is not None:
        fn = getattr(_wm, "to_array_geometry_snapshot", None)
        if callable(fn):
            try:
                converted = fn(obj)
                if isinstance(converted, Mapping):
                    spec = dict(converted)
            except Exception as exc:
                raise GeometryError("invalid_schema", f"wiring_map adapter failed: {type(exc).__name__}: {exc}")
    if spec is None:
        if isinstance(obj, Mapping):
            spec = dict(obj)
        else:
            spec = None
            for attr in ("snapshot", "to_dict", "mapping_dict"):
                fn = getattr(obj, attr, None)
                if callable(fn):
                    try:
                        value = fn()
                    except Exception as exc:
                        raise GeometryError("invalid_schema", f"wiring snapshot {attr}() failed: {type(exc).__name__}: {exc}")
                    if isinstance(value, Mapping):
                        spec = dict(value)
                        break
            if spec is None:
                spec = _wiring_map_attr_spec(obj)
    if spec is None:
        raise GeometryError("invalid_schema", "wiring map object does not expose snapshot()/to_dict() or mapping attributes")
    return validate_geometry_spec(spec, info=info, board_rows=board_rows, board_cols=board_cols,
                                  expected_sensor=expected_sensor,
                                  require_axis_swap_confirmed=require_axis_swap_confirmed,
                                  source=source if source is not None else "wiring_map")


def geometry_from_wiring_candidate(candidate, *, info=None, board_rows=None, board_cols=None,
                                   expected_sensor=None, require_axis_swap_confirmed: bool = True,
                                   source: Optional[str] = None) -> ArrayGeometry:
    """ZH: 由 10B WiringCandidate（或 to_dict）构造几何：未确认的轴交换被拒绝；候选仅相对排列，绝不推断 FPC 绝对脚号。 EN: Build geometry from a 10B WiringCandidate (or to_dict): unconfirmed axis swaps are rejected; candidates are relative order only and never infer absolute FPC pins."""
    return validate_geometry_spec(candidate, info=info, board_rows=board_rows, board_cols=board_cols,
                                  expected_sensor=expected_sensor,
                                  require_axis_swap_confirmed=require_axis_swap_confirmed,
                                  source=source if source is not None else "wiring_gesture")


def wiring_snapshot_for_record(geometry: ArrayGeometry) -> dict:
    """ZH: 录制/档案冻结用接线快照（放入 manifest['wiring'] 或 b.wiring_active；csv_export 自动读取）。 EN: Wiring snapshot for recording/profile freeze (place in manifest['wiring'] or b.wiring_active; csv_export reads it automatically)."""
    return geometry.to_snapshot()


# ---------------------------------------------------------------------------
# Pin templates | ZH: 电气脚号模板（仅已核对硬件；不作为默认）
# ---------------------------------------------------------------------------
def pin_to_board_channel(pin_table: Sequence[int], pin_number: int) -> Optional[int]:
    """ZH: 由 FPC 电气脚号查板端逻辑通道（一基）；该脚未接或越界返回 None。 EN: Look up a 1-based board logical channel by FPC electrical pin number; None when absent/out of range."""
    try:
        pin = int(pin_number)
    except Exception:
        return None
    for channel, p in enumerate(pin_table, 1):
        if int(p) == pin:
            return channel
    return None


def pin_continuous_sensor_to_board(axis: str, sensor_lines: int, pin_table: Optional[Mapping] = None) -> list:
    """ZH: “按连接器电气脚号连续接入”：传感器第 i 根线接电气脚 i（一基），返回传感器→板端通道列表；仅用于已核实硬件版本的模板，不默认启用。 EN: 'continuous by connector electrical pin': sensor line i connects to electrical pin i (1-based), returning sensor->board channels; a template for verified hardware revisions only, never the default."""
    table = pin_table or L1_FPC_PIN_TABLE
    key = str(axis).strip().lower()
    pins = table.get("rows" if key in ("row", "rows", "r") else "cols")
    out = []
    for i in range(1, int(sensor_lines) + 1):
        out.append(pin_to_board_channel(pins, i))
    return out


def first_n_sensor_to_board(board_channels: int, sensor_lines: int, *, reverse: bool = False) -> list:
    """ZH: “按板端逻辑前 N 路”（可选反序）的传感器→板端通道模板。 EN: 'first N board logical channels' (optionally reversed) sensor->board channel template."""
    chosen = list(range(1, min(int(sensor_lines), int(board_channels)) + 1))
    if reverse:
        chosen = list(reversed(chosen))
    return chosen


def build_sensor_order_spec(board_rows: int, board_cols: int, sensor_row_to_board: Sequence,
                            sensor_col_to_board: Sequence, *, axis_swap: bool = False,
                            sensor_rows: Optional[int] = None, sensor_cols: Optional[int] = None,
                            unused_board_rows: Optional[Sequence] = None,
                            unused_board_cols: Optional[Sequence] = None,
                            name: str = "", source: str = "template") -> dict:
    """ZH: 由“按传感器顺序的板端通道”构造普通映射规格（示例 [5,1,12,3,7,8,4,10,2]/[9,2,6,12,1,7,4,5,10] 即此形式）；未列出的板端通道自动成为已确认未接。 EN: Build a plain mapping spec from sensor-order board channels (the example [5,1,12,3,7,8,4,10,2]/[9,2,6,12,1,7,4,5,10] uses this form); unlisted board channels become confirmed unused automatically."""
    sr2b = [int(v) if v is not None else None for v in sensor_row_to_board]
    sc2b = [int(v) if v is not None else None for v in sensor_col_to_board]
    spec = {
        "schema": GEOMETRY_SCHEMA,
        "board_rows": int(board_rows), "board_cols": int(board_cols),
        "sensor_rows": int(sensor_rows if sensor_rows is not None else len(sr2b)),
        "sensor_cols": int(sensor_cols if sensor_cols is not None else len(sc2b)),
        "axis_swap": bool(axis_swap), "axis_swap_confirmed": True if axis_swap else False,
        "sensor_row_to_board": sr2b, "sensor_col_to_board": sc2b,
        "mapping_complete": True, "source": source, "name": name,
    }
    if unused_board_rows is not None:
        spec["unused_board_rows"] = [int(v) for v in unused_board_rows]
    if unused_board_cols is not None:
        spec["unused_board_cols"] = [int(v) for v in unused_board_cols]
    return spec


# ---------------------------------------------------------------------------
# Module-level aliases | ZH: 模块级别名
# ---------------------------------------------------------------------------
def analyse_frame(geometry: ArrayGeometry, raw_codes) -> LogicalObservation:
    """ZH: 等同 geometry.analyse(raw_codes)。 EN: Same as geometry.analyse(raw_codes)."""
    return geometry.analyse(raw_codes)


def board_diagnostic(geometry: ArrayGeometry, raw_codes) -> BoardDiagnostic:
    """ZH: 等同 geometry.board_diagnostic(raw_codes)。 EN: Same as geometry.board_diagnostic(raw_codes)."""
    return geometry.board_diagnostic(raw_codes)


def logical_stats(geometry: ArrayGeometry, raw_codes) -> dict:
    """ZH: 等同 geometry.logical_stats(raw_codes)。 EN: Same as geometry.logical_stats(raw_codes)."""
    return geometry.logical_stats(raw_codes)


def logical_quality_counts(geometry: ArrayGeometry, raw_codes) -> list:
    """ZH: 等同 geometry.logical_quality_counts(raw_codes)。 EN: Same as geometry.logical_quality_counts(raw_codes)."""
    return geometry.logical_quality_counts(raw_codes)


def colormap_range(geometry: ArrayGeometry, raw_codes):
    """ZH: 等同 geometry.colormap_range(raw_codes)。 EN: Same as geometry.colormap_range(raw_codes)."""
    return geometry.colormap_range(raw_codes)


def unused_activity(geometry: ArrayGeometry, raw_codes) -> dict:
    """ZH: 等同 geometry.unused_activity(raw_codes)。 EN: Same as geometry.unused_activity(raw_codes)."""
    return geometry.unused_activity(raw_codes)


def sensor_view(geometry: ArrayGeometry, rows=None, cols=None, *, label: str = "") -> SensorView:
    """ZH: 等同 geometry.sensor_view(rows, cols, label=...)。 EN: Same as geometry.sensor_view(rows, cols, label=...)."""
    return geometry.sensor_view(rows, cols, label=label)


def identity_geometry(board_rows: int = 12, board_cols: Optional[int] = None, **kwargs) -> ArrayGeometry:
    """ZH: ArrayGeometry.identity 的函数别名。 EN: Function alias of ArrayGeometry.identity."""
    return ArrayGeometry.identity(board_rows, board_cols, **kwargs)


__all__ = [
    "GEOMETRY_SCHEMA", "VIEW_SCHEMA", "MAPPING_VERSION", "L1_FPC_PIN_TABLE", "COMMON_EXPORT_COLUMNS",
    "UNUSED_SEMANTICS", "STATE_MAPPED", "STATE_UNUSED", "STATE_UNDETERMINED",
    "CELL_USED_OK", "CELL_USED_BAD", "CELL_UNUSED", "CELL_UNUSED_ACTIVE", "VIEW_VISIBLE", "VIEW_HIDDEN",
    "GeometryError", "ArrayGeometry", "LogicalObservation", "BoardDiagnostic", "SensorView",
    "validate_geometry_spec", "analyze_geometry_spec", "check_geometry_compatibility",
    "geometry_from_info", "geometry_for_board", "geometry_for_sensor", "geometry_from_manifest",
    "geometry_for_record", "geometry_from_wiring_map", "geometry_from_wiring_candidate",
    "wiring_snapshot_for_record", "analyse_frame", "board_diagnostic", "logical_stats",
    "logical_quality_counts", "colormap_range", "unused_activity", "sensor_view", "identity_geometry",
    "board_axis_labels", "gesture_crossed_lines", "gesture_axis_channels", "gesture_target_seconds",
    "gesture_check_seconds", "gesture_guidance", "csv_column_plan", "csv_point_columns",
    "csv_expected_columns", "csv_point_board_flat", "csv_selection_kwargs", "csv_export_metadata",
    "attach_export_mapping", "pin_to_board_channel", "pin_continuous_sensor_to_board",
    "first_n_sensor_to_board", "build_sensor_order_spec", "L1_FPC_PIN_TABLE",
]
