"""ZH: 工作台 08 流式 CSV 导出服务（纯核心，不依赖 Qt）。

支持来源：正式记录目录、已整理完成（ready）或中断且已确认（interrupted+ack）的本机草稿、
冻结的当前帧快照、以及仅用于容量核算/测试的合成帧源。整段全阵列导出使用流式索引读取器，
逐帧读取并校验 CRC 一次，不通过 Recording.__init__ 把整份索引载入内存。

设计要点：
  - 默认宽表：每帧一行；长表：每帧每测点一行；当前帧网格：行×列标签表。
  - 字段名、质量枚举、坐标、时间定义均为稳定 ASCII，不随界面语言/主题变化。
  - 输出 UTF-8 BOM + 逗号 + CRLF；CSV 内不含任何自由文本/本机路径，自由文本仅进元数据并做
    公式注入前缀中和。
  - 默认按 256 MiB 或 1,000,000 数据行先到者分卷；多卷输出到同名独立目录 + manifest.json；
    先写本任务专属临时目录，校验后原子提交，绝不覆盖已有文件。
  - 预估仅按首/中/末等均匀样本外推（estimate_only）；进度 ETA 按实测吞吐更新，与实验时长分开。

EN: Workbench 08 streaming CSV export service (pure core, no Qt).

Sources: formal recording directory, finalized ready or interrupted-with-ack local draft, frozen
current-frame snapshot, and a synthetic frame source used only for capacity counting/tests. Full-array
exports stream index.jsonl + frames.bin in bounded batches, verify each frame CRC once, and never load
the entire index through Recording.__init__.

Design: wide table = one row per frame (default); long table = one row per frame x point; matrix =
row x col labelled grid. Field names, quality enums, coordinates and time definitions are stable ASCII
independent of UI language/theme. Output is UTF-8 BOM + comma + CRLF. CSV cells never contain free text
or local paths; free text appears only in metadata and is neutralised against formula prefixes. Default
chunking is 256 MiB or 1,000,000 data rows, whichever comes first. Multi-volume output goes to a
same-named dedicated directory with manifest.json. Files are staged in a task-owned temp directory and
committed atomically; existing files are never overwritten. Size estimates are sampled and explicitly
labelled estimate-only; progress ETA uses measured throughput and is kept separate from experiment duration.
"""
from __future__ import annotations

import csv
import errno
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import numpy as np

from . import protocol as P
from . import r16

SCHEMA = "arrayreader.csv_export/1"
RECORDING_SCHEMA = "arrayreader.recording/1"
DEFAULT_MAX_CHUNK_BYTES = 256 * 1024 * 1024
DEFAULT_MAX_CHUNK_ROWS = 1_000_000
EXCEL_MAX_ROWS = 1_048_576
EXCEL_MAX_COLUMNS = 16_384
SPACE_MARGIN_RATIO = 0.10
MAPPING_SCHEMA = "arrayreader.export.mapping/1"
SENSOR_CONTEXT_SCHEMA = "arrayreader.sensor_context/1"
COORDINATE_SPACES = ("sensor", "board")
TMP_PREFIX = ".ar_csv_tmp_"
LOCK_NAME = ".arrayreader_csv_export.lock"
FRAME_KEYS = ("frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc")
UNWRAPPED_KEY = "device_us_unwrapped"
MEASURE_ORDER = ("ohm", "code", "quality", "pressure")
WIDE_SUFFIX = {"ohm": "ohm", "code": "code", "quality": "quality", "pressure": "kPa"}
LONG_COLUMN = {"ohm": "resistance_ohm", "code": "code", "quality": "quality", "pressure": "pressure_kPa"}
TEMP_COLUMNS = ["host_utc", "host_rel_s", "frame_us", "boot", "source_id", "kind",
                "status", "value_c", "value_centi_c", "sample_us", "age_us"]
CONTENTS = ("full_array", "points", "range", "frame", "temperature")
LAYOUTS = ("wide", "long", "matrix")
RANGE_MODES = ("all", "time", "frames", "last", "duration")
EXTRACT_MODES = ("none", "every_n", "every_dt")
QUALITY_DEFINITIONS = {
    "ok": "valid R16 code (0..65000); ohm column carries the decoded value (0 ohm is valid)",
    "reserved": "reserved R16 status code (65001..65532); ohm/pressure blank",
    "saturated": "saturated R16 code 65533; ohm/pressure blank",
    "over_range": "over-range R16 code 65534; ohm/pressure blank",
    "invalid": "invalid R16 code 65535; ohm/pressure blank",
}
TIME_DEFINITIONS = {
    "frame_index": "0-based original frame ordinal in the source record index; never renumbered by range/extraction",
    "seq": "device frame sequence number as recorded",
    "device_us_raw": "raw 32-bit wrapping device microsecond counter, preserved unchanged",
    "device_us_unwrapped": "optional: device microseconds unwrapped across 32-bit rollover relative to the original first frame (per session)",
    "host_rel_s": "host receive monotonic time relative to the ORIGINAL first frame of the record, in seconds with 6 fractional digits (microseconds)",
    "host_utc": "host receive wall clock in ISO 8601 UTC with 6 fractional digits",
}


# ---------------------------------------------------------------------------
# Errors | ZH: 异常
# ---------------------------------------------------------------------------
class CsvExportError(RuntimeError):
    """ZH: 带稳定 code 的 CSV 导出错误；UI 按 code 本地化。 EN: CSV export error carrying a stable code; UI localises by code."""

    def __init__(self, code: str, message: str = "", details: Optional[dict] = None):
        self.code = str(code or "error")
        self.message = message or self.code
        self.details = dict(details or {})
        super().__init__(f"{self.code}: {self.message}" if self.message != self.code else self.code)


# ---------------------------------------------------------------------------
# Value formatting & parsing | ZH: 数值格式化与解析
# ---------------------------------------------------------------------------
def format_ohm(ohm) -> str:
    "ZH: 欧姆数值：最多 3 位小数并去尾零；0 保留为 0；NaN/None 为空。 EN: Ohm value: at most 3 decimals trimmed; 0 stays 0; NaN/None blank."
    if ohm is None:
        return ""
    try:
        v = float(ohm)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(v):
        return ""
    text = f"{v:.3f}".rstrip("0").rstrip(".")
    if text in ("", "-0", "+0"):
        return "0"
    return text


def format_pressure(kpa) -> str:
    "ZH: 压力 kPa：最多 6 位小数并去尾零；非有限值为空。 EN: Pressure kPa: at most 6 decimals trimmed; non-finite blank."
    if kpa is None:
        return ""
    try:
        v = float(kpa)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(v):
        return ""
    text = f"{v:.6f}".rstrip("0").rstrip(".")
    if text in ("", "-0", "+0"):
        return "0"
    return text


def format_rel_seconds(rel_ns: int) -> str:
    "ZH: 纳秒整数 → 秒文本（微秒精度，6 位小数），避免浮点累计误差。 EN: Integer nanoseconds to seconds text (microsecond precision, 6 decimals), avoiding float drift."
    rel_ns = int(rel_ns)
    sign = "-" if rel_ns < 0 else ""
    sec, rem = divmod(abs(rel_ns), 1_000_000_000)
    return f"{sign}{sec}.{rem // 1000:06d}"


def format_iso_utc_ns(unix_ns: int) -> str:
    "ZH: 纳秒时间戳 → ISO 8601 UTC，保留 6 位小数秒（微秒，截断）。 EN: Nanosecond epoch to ISO 8601 UTC with 6 fractional digits (microseconds, truncated)."
    unix_ns = int(unix_ns)
    sec, rem = divmod(unix_ns, 1_000_000_000)
    dt = datetime.fromtimestamp(sec, timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{rem // 1000:06d}Z"


def format_hms(seconds: float) -> str:
    "ZH: 秒 → HH:MM:SS.ffffff；小时可超过 24。 EN: Seconds to HH:MM:SS.ffffff; hours may exceed 24."
    try:
        total = max(0.0, float(seconds or 0.0))
    except (TypeError, ValueError):
        total = 0.0
    micro = int(round(total * 1_000_000.0))
    hours, rem = divmod(micro, 3_600_000_000)
    minutes, rem = divmod(rem, 60_000_000)
    secs, frac = divmod(rem, 1_000_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{frac:06d}"


_TIME_RE = re.compile(r"^\s*(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d+)?)\s*$")


def parse_time_text(text) -> float:
    """ZH: 解析时间范围文本：秒("12.5")、MM:SS(.fff) 或 HH:MM:SS(.ffffff)；小时可超过 24。
    EN: Parse time-range text: seconds ("12.5"), MM:SS(.fff) or HH:MM:SS(.ffffff); hours may exceed 24."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        value = float(text)
        if not math.isfinite(value) or value < 0:
            raise CsvExportError("invalid_time", f"time must be a non-negative finite number: {text!r}")
        return value
    raw = "" if text is None else str(text).strip()
    m = _TIME_RE.match(raw)
    if not m:
        raise CsvExportError("invalid_time", f"cannot parse time {raw!r}; use HH:MM:SS.ffffff")
    h_text, m_text, s_text = m.group(1), m.group(2), m.group(3)
    seconds = float(s_text)
    minutes = 0
    hours = 0
    if h_text is not None and m_text is not None:
        hours = int(h_text)
        minutes = int(m_text)
    elif m_text is not None:
        minutes = int(m_text)
    elif h_text is not None:
        # only one colon: HH:SS is not standard; treat as MM:SS (h_text is minutes)
        minutes = int(h_text)
        hours = 0
    if minutes >= 60 or (":" in raw and seconds >= 60):
        raise CsvExportError("invalid_time", f"minutes/seconds out of range in {raw!r}")
    return hours * 3600.0 + minutes * 60.0 + seconds


def parse_time_ns(text) -> int:
    "ZH: 解析时间文本为整数纳秒（四舍五入到纳秒）。 EN: Parse time text into integer nanoseconds (rounded to ns)."
    return int(round(parse_time_text(text) * 1_000_000_000.0))


def coord_width(rows: int, cols: int) -> int:
    "ZH: 坐标标签宽度至少两位（100×100 → 3）。 EN: Coordinate label width, at least two digits (100x100 -> 3)."
    return max(2, len(str(max(int(rows or 0), int(cols or 0), 1))))


def format_cell_ref(row0: int, col0: int, rows: int, cols: int) -> str:
    "ZH: 0 基逻辑坐标 → R01C01（1 基、补零）。 EN: 0-based logical coordinates to R01C01 (1-based, zero padded)."
    w = coord_width(rows, cols)
    return f"R{int(row0) + 1:0{w}d}C{int(col0) + 1:0{w}d}"


_CELL_REF_RE = re.compile(r"^[Rr]\s*(\d+)\s*[Cc]\s*(\d+)$")


def parse_cell_refs(text, rows: int, cols: int) -> list:
    "ZH: 解析 R03C08 列表（逗号/分号/空白分隔），返回去重后的 0 基 (row, col)；越界抛 point_out_of_range。 EN: Parse R03C08 list (comma/semicolon/whitespace separated), returning unique 0-based (row, col); out-of-range raises point_out_of_range."
    raw = str(text or "").replace("，", ",").replace("；", ";")
    tokens = [t for t in re.split(r"[,;\s]+", raw.strip()) if t]
    out = []
    seen = set()
    for token in tokens:
        m = _CELL_REF_RE.match(token)
        if not m:
            raise CsvExportError("invalid_point", f"invalid point reference {token!r}; expected like R03C08")
        r1, c1 = int(m.group(1)), int(m.group(2))
        if not (1 <= r1 <= rows and 1 <= c1 <= cols):
            raise CsvExportError("point_out_of_range", f"point {token} is outside {rows}x{cols}")
        key = (r1 - 1, c1 - 1)
        if key not in seen:
            seen.add(key)
            out.append(key)
    if not out:
        raise CsvExportError("empty_selection", "no points selected")
    return out


def sanitize_free_text(value, *, limit: int = 240) -> str:
    """ZH: 元数据自由文本的中和：去控制字符、截断，并对表格公式前缀 (= + - @ Tab CR) 加单引号。
    仅元数据使用；CSV 数据列不含自由文本。
    EN: Neutralise free text in metadata: strip control chars, clamp length, and prefix a single quote
    for spreadsheet formula prefixes (= + - @ Tab CR). Used in metadata only; CSV data never carries free text."""
    text = "" if value is None else str(value)
    text = "".join(ch if (ch >= " " or ch == "\t") else " " for ch in text).strip()
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    if len(text) > limit:
        text = text[: max(0, limit - 1)] + "…"
    return text


def csv_escape(cell) -> str:
    "ZH: 标准 CSV 单元格转义（逗号、双引号、CR/LF 时加引号并双写引号）。 EN: Standard CSV cell escaping (quote and double quotes when cell has comma, quote, CR or LF)."
    text = "" if cell is None else str(cell)
    if any(ch in text for ch in (",", '"', "\r", "\n")):
        return '"' + text.replace('"', '""') + '"'
    return text


def _safe_cell(text) -> str:
    "ZH: 已知安全的数据单元格（数字/ASCII 枚举/ISO 时间）快速输出；若含特殊字符则走标准转义。 EN: Fast path for known-safe data cells (numbers/ASCII enums/ISO time); falls back to standard escaping if special characters appear."
    s = "" if text is None else str(text)
    if any(ch in s for ch in (",", '"', "\r", "\n")):
        return csv_escape(s)
    return s


def _join_row(cells) -> str:
    return ",".join(_safe_cell(c) for c in cells)


def _sanitize_filename_component(value, fallback: str = "record", limit: int = 56) -> str:
    "ZH: 文件名片段：保留中文/空格，替换 Windows 非法字符，去尾点与空格。 EN: Filename fragment: keeps Chinese/spaces, replaces Windows-illegal characters, trims trailing dots/spaces."
    text = "" if value is None else str(value)
    text = "".join("_" if (ch in '<>:"/\\|?*' or ord(ch) < 32) else ch for ch in text)
    text = text.strip(" .")
    if len(text) > limit:
        text = text[:limit].rstrip(" .")
    return text or fallback


def _now_iso(ts: Optional[float] = None) -> str:
    dt = datetime.fromtimestamp(time.time() if ts is None else float(ts), timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _sim_flag(board: dict, session: dict, manifest: dict) -> bool:
    b = board or {}
    s = session or {}
    source = str(b.get("source") or s.get("source") or "").lower()
    if source == "sim":
        return True
    try:
        if int(b.get("model", -1)) == 0xFF01:
            return True
    except (TypeError, ValueError):
        pass
    key = str(b.get("key") or "")
    if key.startswith("sim:") or str(b.get("source") or "") == "sim":
        return True
    return bool(manifest.get("sim"))


def _direction_of(session: dict, board: dict) -> str:
    s = session or {}
    d = str(s.get("direction") or "").upper()
    if d in ("FWD", "REV"):
        return d
    code = s.get("direction_code")
    try:
        if int(code) == 2:
            return "REV"
        if int(code) == 1:
            return "FWD"
    except (TypeError, ValueError):
        pass
    b = board or {}
    bd = str(b.get("direction") or "").upper()
    return bd if bd in ("FWD", "REV") else "FWD"


def _pick_info(manifest: dict) -> dict:
    infos = manifest.get("info_by_role") or {}
    for k in ("1", 1):
        if str(k) in infos:
            return infos[str(k)] or {}
    for v in infos.values():
        if isinstance(v, dict):
            return v
    return {}


def _normalize_method(value) -> str:
    "ZH: 标定插值方法规范化：linear 保留；其余（含缺省/pchip）按 pchip。 EN: Normalise calibration interpolation method: linear kept; everything else (including default/pchip) uses pchip."
    text = str(value or "").strip().lower()
    return "linear" if text == "linear" else "pchip"


def _calibration_summary(snapshot) -> dict:
    "ZH: 录制时标定快照的公共摘要（不含本地路径/备注）。 EN: Public summary of the recording-time calibration snapshot (no local paths/notes)."
    if not isinstance(snapshot, dict) or not snapshot:
        return {"present": False, "method": None, "point_count": 0, "reason": "no_calibration"}
    pts = []
    for item in snapshot.get("points") or []:
        try:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                r, p = float(item[0]), float(item[1])
                if math.isfinite(r) and math.isfinite(p):
                    pts.append((r, p))
        except (TypeError, ValueError):
            continue
    method = _normalize_method(snapshot.get("method"))
    out = {
        "present": len(pts) >= 2,
        "sensor_id": sanitize_free_text(snapshot.get("sensor_id", ""), limit=120),
        "version": sanitize_free_text(snapshot.get("version", ""), limit=80),
        "method": method,
        "method_raw": sanitize_free_text(snapshot.get("method", ""), limit=40),
        "direction": sanitize_free_text(snapshot.get("direction", ""), limit=60),
        "unit_p": sanitize_free_text(snapshot.get("unit_p", "kPa"), limit=20),
        "point_count": len(pts),
    }
    if pts:
        rs = [p[0] for p in pts]
        ps = [p[1] for p in pts]
        out["resistance_range_ohm"] = [min(rs), max(rs)]
        out["pressure_range_kPa"] = [min(ps), max(ps)]
    if len(pts) < 2:
        out["reason"] = "invalid_calibration" if snapshot else "no_calibration"
    return out


# ---------------------------------------------------------------------------
# Pressure model built from the recording-time calibration snapshot | ZH: 录制时标定快照上的压力模型
# ---------------------------------------------------------------------------
_OHM_TEXT_LUT = None
_QUALITY_TEXT_LUT = None
_CODE_TEXT_LUT = None


def _ensure_luts():
    global _OHM_TEXT_LUT, _QUALITY_TEXT_LUT, _CODE_TEXT_LUT
    if _OHM_TEXT_LUT is None:
        ohm = [""] * 65536
        for code in range(65001):
            ohm[code] = format_ohm(float(r16.R16_LUT[code]))
        _OHM_TEXT_LUT = ohm
    if _QUALITY_TEXT_LUT is None:
        q = [""] * 65536
        for code in range(65536):
            q[code] = r16.QUALITY_CODES[int(r16.QUALITY_ID[code])]
        _QUALITY_TEXT_LUT = q
    if _CODE_TEXT_LUT is None:
        _CODE_TEXT_LUT = [str(i) for i in range(65536)]
    return _OHM_TEXT_LUT, _QUALITY_TEXT_LUT, _CODE_TEXT_LUT


class PressureModel:
    """ZH: 仅使用录制清单中的标定快照与插值方法，向量化生成 65536 项压力文本查找表。
    越界/无标定/无效/0 Ω 留空；与 calibration.pressure_for_resistance 的 G=1/R 分段线性/PCHIP 数学一致。
    EN: Builds a 65536-entry pressure text lookup table vectorised strictly from the recording manifest
    calibration snapshot and its interpolation method. Out-of-range/no calibration/invalid/0 ohm stay blank;
    math matches calibration.pressure_for_resistance (G=1/R piecewise linear / PCHIP)."""

    def __init__(self, snapshot, *, method: Optional[str] = None):
        self.summary = _calibration_summary(snapshot)
        self.present = False
        self.method = method or "pchip"
        self.reason = "no_calibration"
        self.text = [""] * 65536
        self.values = np.full(65536, np.nan, dtype=np.float64)
        self._build(snapshot, method)

    def _build(self, snapshot, method_override):
        if not isinstance(snapshot, dict) or not snapshot:
            return
        raw_pts = []
        for item in snapshot.get("points") or []:
            try:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    r, p = float(item[0]), float(item[1])
                    if math.isfinite(r) and math.isfinite(p) and r > 0:
                        raw_pts.append((r, p))
            except (TypeError, ValueError):
                continue
        if len(raw_pts) < 2:
            self.reason = "invalid_calibration"
            return
        method = _normalize_method(method_override if method_override is not None else snapshot.get("method"))
        try:
            raw_pts.sort(key=lambda p: 1.0 / p[0])
            xs = np.array([1.0 / p[0] for p in raw_pts], dtype=float)
            ys = np.array([p[1] for p in raw_pts], dtype=float)
            if np.any(np.diff(xs) <= 0):
                self.reason = "invalid_calibration"
                return
            if method == "pchip":
                from . import calibration as _calib
                slopes = _calib._pchip_slopes(xs, ys)
            else:
                slopes = None
        except Exception:
            self.reason = "invalid_calibration"
            return
        self.method = method
        self.present = True
        self.reason = ""
        ohms = r16.R16_LUT[:65001].astype(np.float64)
        gs = np.full(65001, np.nan, dtype=np.float64)
        pos = ohms > 0
        gs[pos] = 1.0 / ohms[pos]
        in_range = pos & (gs >= xs[0] * (1 - 1e-12)) & (gs <= xs[-1] * (1 + 1e-12))
        vals = np.full(65001, np.nan, dtype=np.float64)
        idx_valid = np.nonzero(in_range)[0]
        if idx_valid.size:
            g = gs[idx_valid]
            if method == "linear":
                vals[idx_valid] = np.interp(g, xs, ys)
            else:
                i = np.searchsorted(xs, g, side="right") - 1
                i = np.clip(i, 0, len(xs) - 2)
                h = xs[i + 1] - xs[i]
                t = (g - xs[i]) / h
                h00 = 2 * t ** 3 - 3 * t ** 2 + 1
                h10 = t ** 3 - 2 * t ** 2 + t
                h01 = -2 * t ** 3 + 3 * t ** 2
                h11 = t ** 3 - t ** 2
                vals[idx_valid] = h00 * ys[i] + h10 * h * slopes[i] + h01 * ys[i + 1] + h11 * h * slopes[i + 1]
        self.values[:65001] = vals
        self.text = ["" if not math.isfinite(float(v)) else format_pressure(float(v)) for v in self.values]

    def metadata(self) -> dict:
        return {
            "calibration_present": bool(self.present),
            "sensor_id": self.summary.get("sensor_id", ""),
            "version": self.summary.get("version", ""),
            "method": self.method,
            "unit": "kPa",
            "decimals": 6,
            "source": "recording-time calibration snapshot in the source manifest; never the current library",
            "blank_rules": [
                "no calibration snapshot or fewer than 2 valid points -> blank",
                "invalid/reserved/saturated/over-range R16 code -> blank",
                "decoded resistance outside the recorded calibration resistance range (or 0 ohm) -> blank",
            ],
            "reason": self.reason,
        }


# ---------------------------------------------------------------------------
# Option dataclasses | ZH: 选项数据类
# ---------------------------------------------------------------------------
@dataclass
class ChunkPolicy:
    """ZH: 分卷策略：auto=256 MiB 或 1,000,000 数据行先到者；single=单文件；custom=自定义字节/帧数/时间。
    EN: Chunk policy: auto = 256 MiB or 1,000,000 data rows whichever first; single = one file; custom = bytes/frames/seconds."""

    mode: str = "auto"
    max_bytes: int = DEFAULT_MAX_CHUNK_BYTES
    max_data_rows: int = DEFAULT_MAX_CHUNK_ROWS
    custom_bytes: Optional[int] = None
    custom_frames: Optional[int] = None
    custom_seconds: Optional[float] = None

    def validate(self):
        mode = str(self.mode or "auto")
        if mode not in ("auto", "single", "custom"):
            raise CsvExportError("invalid_chunk_policy", f"unknown chunk mode {mode!r}")
        if mode == "auto":
            if int(self.max_bytes) <= 0 or int(self.max_data_rows) <= 0:
                raise CsvExportError("invalid_chunk_policy", "auto chunk limits must be positive")
        if mode == "custom":
            vals = [self.custom_bytes, self.custom_frames, self.custom_seconds]
            if all(v is None for v in vals):
                raise CsvExportError("invalid_chunk_policy", "custom chunk mode needs bytes, frames or seconds")
            if self.custom_bytes is not None and int(self.custom_bytes) <= 0:
                raise CsvExportError("invalid_chunk_policy", "custom bytes must be positive")
            if self.custom_frames is not None and int(self.custom_frames) <= 0:
                raise CsvExportError("invalid_chunk_policy", "custom frames must be positive")
            if self.custom_seconds is not None and float(self.custom_seconds) <= 0:
                raise CsvExportError("invalid_chunk_policy", "custom seconds must be positive")
        return self

    def limits(self) -> dict:
        "ZH: 归一化限制（字节/数据行/帧数/秒；None 表示不限制）。 EN: Normalised limits (bytes/data rows/frames/seconds; None = unlimited)."
        mode = str(self.mode or "auto")
        if mode == "single":
            return {"mode": "single", "bytes": None, "data_rows": None, "frames": None, "seconds": None}
        if mode == "custom":
            return {"mode": "custom", "bytes": int(self.custom_bytes) if self.custom_bytes is not None else None,
                    "data_rows": None,
                    "frames": int(self.custom_frames) if self.custom_frames is not None else None,
                    "seconds": float(self.custom_seconds) if self.custom_seconds is not None else None}
        return {"mode": "auto", "bytes": int(self.max_bytes), "data_rows": int(self.max_data_rows),
                "frames": None, "seconds": None}

    def to_dict(self) -> dict:
        return {"mode": str(self.mode or "auto"), "max_bytes": int(self.max_bytes),
                "max_data_rows": int(self.max_data_rows), "custom_bytes": self.custom_bytes,
                "custom_frames": self.custom_frames, "custom_seconds": self.custom_seconds,
                "effective": self.limits()}

    @classmethod
    def from_dict(cls, data) -> "ChunkPolicy":
        data = dict(data or {})
        return cls(mode=str(data.get("mode", "auto")),
                   max_bytes=int(data.get("max_bytes", DEFAULT_MAX_CHUNK_BYTES)),
                   max_data_rows=int(data.get("max_data_rows", DEFAULT_MAX_CHUNK_ROWS)),
                   custom_bytes=(int(data["custom_bytes"]) if data.get("custom_bytes") is not None else None),
                   custom_frames=(int(data["custom_frames"]) if data.get("custom_frames") is not None else None),
                   custom_seconds=(float(data["custom_seconds"]) if data.get("custom_seconds") is not None else None))


@dataclass
class ExtractionSpec:
    "ZH: 抽取：none / every_n（每 N 帧取 1）/ every_dt（每 Δt 取首个实际存在的样本）；抽取未平均。 EN: Extraction: none / every_n / every_dt (first existing sample per dt); sampled, not averaged."

    mode: str = "none"
    every_n: int = 1
    dt_s: Optional[float] = None

    def normalized(self) -> "ExtractionSpec":
        mode = str(self.mode or "none")
        if mode == "none":
            return ExtractionSpec("none", 1, None)
        if mode == "every_n":
            try:
                n = int(self.every_n) if self.every_n is not None else 1
            except (TypeError, ValueError):
                raise CsvExportError("invalid_extraction", "every_n must be an integer >= 1 frame")
            if n < 1:
                raise CsvExportError("invalid_extraction", "every_n must be >= 1 frame")
            if n == 1:
                return ExtractionSpec("none", 1, None)
            return ExtractionSpec("every_n", n, None)
        if mode == "every_dt":
            try:
                dt = float(self.dt_s)
            except (TypeError, ValueError):
                raise CsvExportError("invalid_extraction", "every_dt needs dt_s > 0")
            if not math.isfinite(dt) or dt <= 0:
                raise CsvExportError("invalid_extraction", "every_dt needs dt_s > 0")
            return ExtractionSpec("every_dt", 1, dt)
        raise CsvExportError("invalid_extraction", f"unknown extraction mode {mode!r}")

    @property
    def active(self) -> bool:
        return str(self.mode or "none") != "none"

    def label(self) -> str:
        return "sampled, not averaged" if self.active else "all selected frames"

    def to_dict(self) -> dict:
        n = self.normalized()
        return {"mode": n.mode, "every_n": n.every_n, "dt_s": n.dt_s,
                "sampled": n.active, "label": n.label(),
                "note": "extraction is sampling, not averaging; intervals created by extraction are not dropped frames"}

    @classmethod
    def from_dict(cls, data) -> "ExtractionSpec":
        data = dict(data or {})
        return cls(mode=str(data.get("mode", "none")), every_n=int(data.get("every_n", 1) or 1),
                   dt_s=(float(data["dt_s"]) if data.get("dt_s") is not None else None))


@dataclass
class RangeSpec:
    """ZH: 范围：all；time [start,end)（end None 或 end_inclusive=True 表示含末帧）；frames 两端包含；
    last 最后 N 秒；duration [start, start+duration)。时间相对原记录首帧。
    EN: Range: all; time [start,end) (end None or end_inclusive=True includes last frame); frames both inclusive;
    last N seconds; duration [start, start+duration). Times are relative to the original first frame."""

    mode: str = "all"
    start_s: Optional[float] = None
    end_s: Optional[float] = None
    end_inclusive: bool = False
    start_frame: Optional[int] = None
    end_frame: Optional[int] = None
    seconds: Optional[float] = None
    duration_s: Optional[float] = None

    def normalized(self) -> "RangeSpec":
        mode = str(self.mode or "all")
        if mode not in RANGE_MODES:
            raise CsvExportError("invalid_range", f"unknown range mode {mode!r}")
        if mode == "all":
            return RangeSpec("all")
        if mode == "time":
            start = self.start_s if self.start_s is not None else 0.0
            try:
                start = float(start)
                end = None if self.end_s is None else float(self.end_s)
            except (TypeError, ValueError):
                raise CsvExportError("invalid_range", "time range needs numeric start/end")
            if not math.isfinite(start) or start < 0:
                raise CsvExportError("invalid_range", "time range start must be >= 0")
            if end is not None:
                if not math.isfinite(end) or end < 0:
                    raise CsvExportError("invalid_range", "time range end must be >= 0")
                if end < start:
                    raise CsvExportError("invalid_range", "time range end must be >= start")
            inclusive = bool(self.end_inclusive) or end is None
            if end is None:
                inclusive = True
            return RangeSpec("time", start_s=start, end_s=end, end_inclusive=inclusive)
        if mode == "frames":
            if self.start_frame is None or self.end_frame is None:
                raise CsvExportError("invalid_range", "frame range needs start_frame and end_frame")
            sf, ef = int(self.start_frame), int(self.end_frame)
            if sf < 0 or ef < 0:
                raise CsvExportError("invalid_range", "frame indices are 0-based and must be >= 0")
            if ef < sf:
                raise CsvExportError("invalid_range", "end_frame must be >= start_frame")
            return RangeSpec("frames", start_frame=sf, end_frame=ef)
        if mode == "last":
            try:
                sec = float(self.seconds)
            except (TypeError, ValueError):
                raise CsvExportError("invalid_range", "last-N range needs seconds > 0")
            if not math.isfinite(sec) or sec <= 0:
                raise CsvExportError("invalid_range", "last-N range needs seconds > 0")
            return RangeSpec("last", seconds=sec)
        # duration
        start = self.start_s if self.start_s is not None else 0.0
        try:
            start = float(start)
            dur = float(self.duration_s)
        except (TypeError, ValueError):
            raise CsvExportError("invalid_range", "custom duration needs start >= 0 and duration_s > 0")
        if not math.isfinite(start) or start < 0 or not math.isfinite(dur) or dur <= 0:
            raise CsvExportError("invalid_range", "custom duration needs start >= 0 and duration_s > 0")
        return RangeSpec("duration", start_s=start, duration_s=dur, end_inclusive=bool(self.end_inclusive))

    def to_dict(self) -> dict:
        return {"mode": str(self.mode or "all"), "start_s": self.start_s, "end_s": self.end_s,
                "end_inclusive": bool(self.end_inclusive), "start_frame": self.start_frame,
                "end_frame": self.end_frame, "seconds": self.seconds, "duration_s": self.duration_s}

    @classmethod
    def from_dict(cls, data) -> "RangeSpec":
        data = dict(data or {})
        return cls(mode=str(data.get("mode", "all")), start_s=data.get("start_s"), end_s=data.get("end_s"),
                   end_inclusive=bool(data.get("end_inclusive", False)), start_frame=data.get("start_frame"),
                   end_frame=data.get("end_frame"), seconds=data.get("seconds"), duration_s=data.get("duration_s"))


@dataclass
class Selection:
    """ZH: 一次导出的全部选项。points 为 0 基 (row, col)；rows/cols 为包含两端的 0 基区间；
    frame_index 为 0 基原帧号（content=frame 时使用）；范围/抽取规则见 RangeSpec/ExtractionSpec。
    EN: All options for one export. points are 0-based (row, col); rows/cols are inclusive 0-based ranges;
    frame_index is the 0-based original frame index (for content=frame)."""

    content: str = "full_array"
    layout: str = "wide"
    points: Optional[list] = None
    rows: Optional[tuple] = None
    cols: Optional[tuple] = None
    frame_index: Optional[int] = None
    range: RangeSpec = field(default_factory=RangeSpec)
    extraction: ExtractionSpec = field(default_factory=ExtractionSpec)
    measures: tuple = ("ohm",)
    include_unwrapped: bool = False
    chunks: ChunkPolicy = field(default_factory=ChunkPolicy)
    metadata: bool = True
    excel_ack: bool = False
    split_columns: bool = True
    max_columns_per_table: int = EXCEL_MAX_COLUMNS
    coordinate_space: str = "sensor"
    mapping: Optional[dict] = None

    def normalized(self) -> "Selection":
        sel = Selection.from_dict(self.to_dict())
        if sel.content not in CONTENTS:
            raise CsvExportError("invalid_content", f"unknown content {sel.content!r}")
        if sel.content == "temperature":
            sel.layout = "events"
        elif sel.layout not in LAYOUTS:
            raise CsvExportError("invalid_layout", f"unknown layout {sel.layout!r}")
        if sel.content == "temperature" and sel.layout not in ("events", "wide", "long"):
            raise CsvExportError("invalid_layout", "temperature export supports only the event stream layout")
        if sel.content == "temperature":
            sel.layout = "events"
        measures = []
        for m in sel.measures or ():
            m = str(m)
            if m not in MEASURE_ORDER:
                raise CsvExportError("invalid_measure", f"unknown measure {m!r}")
            if m not in measures:
                measures.append(m)
        if not measures:
            raise CsvExportError("no_measures", "select at least one data column (ohm/code/quality/pressure)")
        if sel.content != "temperature":
            sel.measures = tuple(m for m in MEASURE_ORDER if m in measures)
        else:
            sel.measures = tuple(measures)
        sel.extraction = sel.extraction.normalized()
        sel.range = sel.range.normalized()
        sel.chunks = sel.chunks.validate()
        if int(sel.max_columns_per_table) < 8:
            raise CsvExportError("invalid_layout", "max_columns_per_table must be >= 8")
        if str(sel.coordinate_space or "sensor") not in COORDINATE_SPACES:
            raise CsvExportError("invalid_coordinate_space", f"unknown coordinate space {sel.coordinate_space!r}; use sensor or board")
        sel.coordinate_space = str(sel.coordinate_space or "sensor")
        if sel.mapping is not None and hasattr(sel.mapping, "to_dict"):
            try:
                sel.mapping = sel.mapping.to_dict()
            except Exception:
                raise CsvExportError("invalid_mapping", "injected mapping adapter could not be serialised")
        if sel.mapping is not None and not isinstance(sel.mapping, dict):
            raise CsvExportError("invalid_mapping", "injected mapping must be a dict or an object with to_dict()")
        if sel.layout == "matrix" and sel.content not in ("frame", "full_array", "range"):
            raise CsvExportError("invalid_layout", "matrix/grid layout needs a single frame or a dense point set (full_array/range)")
        if sel.layout == "matrix" and sel.content == "frame" and sel.extraction.active:
            raise CsvExportError("invalid_extraction", "extraction does not apply to a single-frame export")
        return sel

    def to_dict(self) -> dict:
        return {
            "content": str(self.content), "layout": str(self.layout),
            "points": [[int(r), int(c)] for r, c in (self.points or [])] if self.points is not None else None,
            "rows": [int(self.rows[0]), int(self.rows[1])] if self.rows is not None else None,
            "cols": [int(self.cols[0]), int(self.cols[1])] if self.cols is not None else None,
            "frame_index": (int(self.frame_index) if self.frame_index is not None else None),
            "range": (self.range.to_dict() if isinstance(self.range, RangeSpec) else dict(self.range or {})),
            "extraction": (self.extraction.to_dict() if isinstance(self.extraction, ExtractionSpec) else dict(self.extraction or {})),
            "measures": list(self.measures or ()), "include_unwrapped": bool(self.include_unwrapped),
            "chunks": (self.chunks.to_dict() if isinstance(self.chunks, ChunkPolicy) else dict(self.chunks or {})),
            "metadata": bool(self.metadata), "excel_ack": bool(self.excel_ack),
            "split_columns": bool(self.split_columns), "max_columns_per_table": int(self.max_columns_per_table),
            "coordinate_space": str(self.coordinate_space or "sensor"),
            "mapping": (self.mapping if isinstance(self.mapping, dict) else None),
        }

    @classmethod
    def from_dict(cls, data) -> "Selection":
        data = dict(data or {})
        pts = data.get("points")
        if pts is not None:
            pts = [(int(r), int(c)) for r, c in pts]
        rows = data.get("rows")
        cols = data.get("cols")
        measures = data.get("measures", ("ohm",))
        return cls(
            content=str(data.get("content", "full_array")),
            layout=str(data.get("layout", "wide")),
            points=pts,
            rows=(tuple(int(v) for v in rows) if rows is not None else None),
            cols=(tuple(int(v) for v in cols) if cols is not None else None),
            frame_index=(int(data["frame_index"]) if data.get("frame_index") is not None else None),
            range=(RangeSpec.from_dict(data.get("range")) if isinstance(data.get("range"), dict) else (data.get("range") or RangeSpec())),
            extraction=(ExtractionSpec.from_dict(data.get("extraction")) if isinstance(data.get("extraction"), dict) else (data.get("extraction") or ExtractionSpec())),
            measures=tuple(measures) if not isinstance(measures, str) else (measures,),
            include_unwrapped=bool(data.get("include_unwrapped", False)),
            chunks=(ChunkPolicy.from_dict(data.get("chunks")) if isinstance(data.get("chunks"), dict) else (data.get("chunks") or ChunkPolicy())),
            metadata=bool(data.get("metadata", True)),
            excel_ack=bool(data.get("excel_ack", False)),
            split_columns=bool(data.get("split_columns", True)),
            max_columns_per_table=int(data.get("max_columns_per_table", EXCEL_MAX_COLUMNS)),
            coordinate_space=str(data.get("coordinate_space", "sensor") or "sensor"),
            mapping=(dict(data["mapping"]) if isinstance(data.get("mapping"), dict) else data.get("mapping")),
        )


@dataclass
class ExportHooks:
    """ZH: 可注入测试/宿主钩子：磁盘空间、可写性、写入失败、逐帧回调、提交前钩子、文档目录、打开目录。
    EN: Injectable test/host hooks: free space, writability, write failure, per-frame callback, before-commit hook, documents dir, opener."""

    free_bytes: Optional[Callable[[Path], Optional[int]]] = None
    writable: Optional[Callable[[Path], bool]] = None
    fail_write: Optional[Callable[[int, int, int], None]] = None
    after_frame: Optional[Callable[[int, int], None]] = None
    before_commit: Optional[Callable[[dict], None]] = None
    now: Optional[Callable[[], float]] = None
    documents_dir: Optional[Callable[[], str]] = None
    open_folder: Optional[Callable[[str], bool]] = None


def _hook_free_bytes(hooks: Optional[ExportHooks], path: Path) -> Optional[int]:
    if hooks is not None and hooks.free_bytes is not None:
        try:
            val = hooks.free_bytes(Path(path))
            return None if val is None else int(val)
        except Exception:
            return None
    try:
        return int(shutil.disk_usage(path).free)
    except Exception:
        return None


def _hook_now(hooks: Optional[ExportHooks]) -> float:
    if hooks is not None and hooks.now is not None:
        try:
            return float(hooks.now())
        except Exception:
            pass
    return time.monotonic()


# ---------------------------------------------------------------------------
# Sources | ZH: 导出源
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class IndexEntry:
    i: int
    seq: int
    us: int
    recv_mono_ns: int
    recv_unix_ns: int
    offset: int
    length: int


def _entry_from_index_line(line: str, ordinal: int) -> IndexEntry:
    "ZH: 解析一行 index.jsonl 为 IndexEntry；字段缺失/类型错误抛 invalid_index。 EN: Parse one index.jsonl line into IndexEntry; missing/mistyped fields raise invalid_index."
    try:
        rec = json.loads(line)
    except Exception as exc:
        raise CsvExportError("invalid_index", f"index line {ordinal + 1} is not valid JSON: {exc}")
    if not isinstance(rec, dict):
        raise CsvExportError("invalid_index", f"index line {ordinal + 1} is not a JSON object")
    idx = rec.get("i", ordinal)
    try:
        idx = int(idx)
        seq = int(rec["seq"])
        us = int(rec["us"])
        recv_mono_ns = int(rec["recv_mono_ns"])
        recv_unix_ns = int(rec["recv_unix_ns"])
        offset = int(rec.get("offset", 0))
        length = int(rec.get("len", 0))
    except (KeyError, TypeError, ValueError) as exc:
        raise CsvExportError("invalid_index", f"index line {ordinal + 1} missing/invalid field: {exc}")
    if idx != ordinal:
        raise CsvExportError("invalid_index", f"index line {ordinal + 1} has i={idx}, expected contiguous ordinal {ordinal}")
    if offset < 0 or length < 0:
        raise CsvExportError("invalid_index", f"index line {ordinal + 1} has negative offset/length")
    return IndexEntry(i=idx, seq=seq, us=us, recv_mono_ns=recv_mono_ns, recv_unix_ns=recv_unix_ns,
                      offset=offset, length=length)


class RecordingSource:
    """ZH: 只读记录源（正式记录或草稿目录）。索引按行流式读取，帧按偏移 seek+read 并完整校验 CRC；
    导出期间持续核对源文件/草稿元数据是否被修改或处置。
    EN: Read-only recording source (formal record or draft directory). Streams index lines, seeks frames and
    fully validates CRC; continuously verifies that source files/draft metadata are not modified or disposed."""

    def __init__(self, directory, *, kind: str = "formal_record", manifest: Optional[dict] = None,
                 name: str = "", record_id: str = "", draft_meta_path: Optional[Path] = None,
                 draft_id: str = "", incomplete: bool = False, source_kind_label: str = ""):
        self.path = Path(directory)
        self.source_dir = self.path
        self.kind = kind
        self.draft_id = draft_id
        self.draft_meta_path = Path(draft_meta_path) if draft_meta_path is not None else None
        self.name = name or self.path.name
        self.record_id = record_id
        self.incomplete = bool(incomplete)
        self.source_kind_label = source_kind_label or kind
        if manifest is None:
            manifest = json.loads((self.path / "manifest.json").read_text(encoding="utf-8"))
        self.manifest = manifest or {}
        info = _pick_info(self.manifest)
        self.rows = int(info.get("rows") or 0)
        self.cols = int(info.get("cols") or 0)
        self.data_len = int(info.get("data_len") or (2 * self.rows * self.cols))
        if self.rows <= 0 or self.cols <= 0 or self.data_len != 2 * self.rows * self.cols:
            raise CsvExportError("unsupported_record", "manifest info does not describe a valid rows x cols matrix")
        self.board = dict(self.manifest.get("board") or {})
        self.session = dict(self.manifest.get("session") or {})
        self.calibration = self.manifest.get("calibration")
        self.sim = _sim_flag(self.board, self.session, self.manifest)
        self.direction = _direction_of(self.session, self.board)
        self.status = str(self.manifest.get("status") or "")
        self._fh = None
        self.index_warnings = []
        self._fingerprint = self._snapshot_files()
        self._draft_meta_sha = self._hash_draft_meta()

    def _snapshot_files(self) -> dict:
        out = {}
        for fname in ("manifest.json", "frames.bin", "index.jsonl", "temps.jsonl", "store.json"):
            p = self.path / fname
            try:
                st = p.stat()
                out[fname] = (int(st.st_size), int(st.st_mtime_ns))
            except OSError:
                out[fname] = None
        return out

    def _hash_draft_meta(self) -> Optional[str]:
        if self.draft_meta_path is None:
            return None
        try:
            return hashlib.sha256(self.draft_meta_path.read_bytes()).hexdigest()
        except OSError:
            return None

    def check_unchanged(self, stage: str = "") -> None:
        "ZH: 核对源未被修改/草稿未被处置；变化则抛出 source_modified。 EN: Verify source unchanged / draft not disposed; raises source_modified."
        current = self._snapshot_files()
        if current != self._fingerprint:
            changed = [k for k in set(current) | set(self._fingerprint) if current.get(k) != self._fingerprint.get(k)]
            raise CsvExportError("source_modified",
                                 "source files changed during export: " + ", ".join(sorted(changed)),
                                 {"stage": stage, "changed": sorted(changed)})
        if self.draft_meta_path is not None:
            sha = self._hash_draft_meta()
            if sha != self._draft_meta_sha:
                raise CsvExportError("source_modified", "draft metadata changed or draft was disposed during export",
                                     {"stage": stage, "reason": "draft_meta_changed", "draft_id": self.draft_id})

    def iter_index(self) -> Iterator[IndexEntry]:
        "ZH: 流式逐行读取 index.jsonl；遇到崩溃留下的半行尾行则忽略并记录警告。 EN: Stream index.jsonl line by line; an incomplete trailing line from a crash is ignored with a warning."
        self.index_warnings = []
        path = self.path / "index.jsonl"
        ordinal = 0
        last_nonempty = False
        try:
            fh = open(path, "r", encoding="utf-8", newline="")
        except OSError as exc:
            raise CsvExportError("source_missing", f"cannot open index.jsonl: {exc}")
        with fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    entry = _entry_from_index_line(line, ordinal)
                except CsvExportError:
                    # ZH: 尾行可能是崩溃时写了一半的记录，与旧读取器一致地停止并忽略。 EN: Trailing partial line from a crash is ignored like the legacy reader.
                    self.index_warnings.append({"code": "index_trailing_partial_ignored", "line": ordinal + 1})
                    break
                ordinal += 1
                last_nonempty = True
                yield entry
        if not last_nonempty:
            self.index_warnings = []

    def open_frames(self):
        if self._fh is None:
            try:
                self._fh = open(self.path / "frames.bin", "rb")
            except OSError as exc:
                raise CsvExportError("source_missing", f"cannot open frames.bin: {exc}")
        return self._fh

    def read_codes(self, entry: IndexEntry) -> np.ndarray:
        "ZH: 读取一帧并做长度/CRC/类型/矩阵长度校验（每帧仅一次）；返回 uint16 行优先码矩阵副本。 EN: Read one frame and validate length/CRC/type/matrix length once; returns a uint16 row-major code array copy."
        fh = self.open_frames()
        try:
            fh.seek(int(entry.offset))
            blob = fh.read(int(entry.length))
        except OSError as exc:
            raise CsvExportError("source_read_failed", f"read frame {entry.i} failed: {exc}", {"frame_index": entry.i})
        if len(blob) != int(entry.length):
            raise CsvExportError("source_read_failed", f"short frame read at frame {entry.i}", {"frame_index": entry.i})
        try:
            fr = P.unpack_frame(blob)
        except P.ProtocolError as exc:
            raise CsvExportError("frame_invalid", f"frame {entry.i} failed CRC/length validation: {exc}", {"frame_index": entry.i})
        if fr.kind != P.DATA:
            raise CsvExportError("frame_invalid", f"frame {entry.i} is not a DATA frame", {"frame_index": entry.i})
        if len(fr.payload) != self.data_len:
            raise CsvExportError("frame_invalid", f"frame {entry.i} payload length {len(fr.payload)} != matrix {self.data_len}", {"frame_index": entry.i})
        return np.frombuffer(fr.payload, dtype="<u2").copy()

    def iter_temps(self) -> Iterator[dict]:
        "ZH: 流式读取温度事件行；半行尾行忽略。 EN: Stream temperature event lines; partial trailing line ignored."
        path = self.path / "temps.jsonl"
        if not path.is_file():
            return
        try:
            fh = open(path, "r", encoding="utf-8", newline="")
        except OSError:
            return
        with fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    break
                if isinstance(ev, dict):
                    yield ev

    def temperature_available(self) -> bool:
        try:
            p = self.path / "temps.jsonl"
            if p.is_file() and p.stat().st_size > 0:
                return True
        except OSError:
            pass
        counts = self.manifest.get("counts") or {}
        try:
            return int(counts.get("temp_events") or 0) > 0
        except (TypeError, ValueError):
            return False

    def close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def summary(self) -> dict:
        "ZH: 轻量来源摘要（不扫描索引）。 EN: Lightweight source summary (no index scan)."
        return {
            "kind": self.kind, "name": sanitize_free_text(self.name, limit=160), "sim": bool(self.sim),
            "record_id": sanitize_free_text(self.record_id, limit=80),
            "geometry": {"rows": int(self.rows), "cols": int(self.cols)},
            "direction": self.direction, "board": _public_board(self.board),
            "session": _public_session(self.session),
            "calibration": _calibration_summary(self.calibration),
            "status": self.status or "unknown", "incomplete": bool(self.incomplete),
            "created_utc": self.manifest.get("created_utc"),
            "ended_utc": self.manifest.get("ended_utc"),
            "started_utc": self.session.get("started_utc"),
            "manifest_frames": int((self.manifest.get("counts") or {}).get("frames") or 0),
            "temperature_available": self.temperature_available(),
            "source_kind_label": self.source_kind_label,
        }


def _public_board(board: dict) -> dict:
    b = board or {}
    return {
        "alias": sanitize_free_text(b.get("alias") or b.get("label") or b.get("name") or "", limit=120),
        "board_id": sanitize_free_text(b.get("board_id") or b.get("model_label") or "", limit=40),
        "model": b.get("model"), "uid_hex": sanitize_free_text(b.get("uid_hex") or "", limit=40),
        "source": sanitize_free_text(b.get("source") or "", limit=20),
        "key": sanitize_free_text(b.get("key") or "", limit=80),
        "app_version": b.get("app_version"), "hw_revision": b.get("hw_revision"),
        "revision": b.get("revision"),
    }


def _public_session(session: dict) -> dict:
    s = session or {}
    out = {}
    for k in ("sid", "boot", "mode", "single", "mhz_req", "mhz_ack", "direction", "direction_code",
              "started_utc", "profile_id", "profile_rev", "protocol_minor"):
        if k in s:
            v = s.get(k)
            out[k] = sanitize_free_text(v, limit=80) if isinstance(v, str) else v
    out["owner_port"] = sanitize_free_text(s.get("owner_port") or "", limit=40)
    return out


class CurrentFrameSource:
    """ZH: 冻结的当前帧快照源：不依赖录制历史，codes 在构造时深拷贝，之后 live 状态变化不影响导出。
    EN: Frozen current-frame snapshot source: needs no recording history; codes are copied at construction so later live changes never affect the export."""

    kind = "current_frame"

    def __init__(self, codes, *, rows: int, cols: int, seq: int = 0, device_us: int = 0,
                 recv_mono_ns: Optional[int] = None, recv_unix_ns: Optional[int] = None,
                 frame_index: int = 0, direction: str = "FWD", board: Optional[dict] = None,
                 session: Optional[dict] = None, calibration: Optional[dict] = None,
                 name: str = "current_frame", record_id: str = "", captured_utc: Optional[str] = None,
                 source_kind_label: str = "current_frame"):
        rows, cols = int(rows), int(cols)
        if rows <= 0 or cols <= 0:
            raise CsvExportError("unsupported_record", "current frame needs rows/cols > 0")
        arr = np.asarray(codes, dtype=np.uint16).reshape(-1)
        if arr.size != rows * cols:
            raise CsvExportError("frame_invalid", f"current frame has {arr.size} codes, expected {rows}x{cols}={rows * cols}")
        self.codes = arr.copy()
        self.rows = rows
        self.cols = cols
        self.data_len = 2 * rows * cols
        self.seq = int(seq or 0) & 0xFFFFFFFF
        self.us = int(device_us or 0) & 0xFFFFFFFF
        now_ns = time.time_ns()
        self.recv_mono_ns = int(recv_mono_ns if recv_mono_ns is not None else now_ns)
        self.recv_unix_ns = int(recv_unix_ns if recv_unix_ns is not None else now_ns)
        self.frame_index = int(frame_index or 0)
        self.board = dict(board or {})
        self.session = dict(session or {})
        self.direction = str(direction or _direction_of(self.session, self.board)).upper()
        if self.direction not in ("FWD", "REV"):
            self.direction = _direction_of(self.session, self.board)
        self.calibration = calibration
        self.sim = _sim_flag(self.board, self.session, {})
        self.name = name or "current_frame"
        self.record_id = record_id
        self.captured_utc = captured_utc or format_iso_utc_ns(self.recv_unix_ns)
        self.source_kind_label = source_kind_label
        self.manifest = {"schema": RECORDING_SCHEMA, "status": "current_frame",
                         "board": self.board, "session": self.session, "calibration": self.calibration,
                         "info_by_role": {"1": {"rows": rows, "cols": cols, "data_len": self.data_len}},
                         "counts": {"frames": 1, "temp_events": 0}}
        self.path = None
        self.source_dir = None
        self.incomplete = False
        self.index_warnings = []

    def check_unchanged(self, stage: str = "") -> None:
        return

    def iter_index(self) -> Iterator[IndexEntry]:
        yield IndexEntry(i=self.frame_index, seq=self.seq, us=self.us, recv_mono_ns=self.recv_mono_ns,
                         recv_unix_ns=self.recv_unix_ns, offset=self.frame_index * self.data_len, length=self.data_len)

    def read_codes(self, entry: IndexEntry) -> np.ndarray:
        if int(entry.i) != self.frame_index:
            raise CsvExportError("frame_out_of_range", f"frozen current frame only contains frame {self.frame_index}")
        return self.codes.copy()

    def iter_temps(self) -> Iterator[dict]:
        return
        yield  # pragma: no cover

    def temperature_available(self) -> bool:
        return False

    def close(self) -> None:
        return

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def summary(self) -> dict:
        return {
            "kind": self.kind, "name": sanitize_free_text(self.name, limit=160), "sim": bool(self.sim),
            "record_id": sanitize_free_text(self.record_id, limit=80),
            "geometry": {"rows": int(self.rows), "cols": int(self.cols)},
            "direction": self.direction, "board": _public_board(self.board),
            "session": _public_session(self.session),
            "calibration": _calibration_summary(self.calibration),
            "status": "current_frame", "incomplete": False,
            "created_utc": self.captured_utc, "ended_utc": self.captured_utc,
            "started_utc": self.session.get("started_utc"), "manifest_frames": 1,
            "temperature_available": False, "source_kind_label": self.source_kind_label,
            "frozen": True, "captured_utc": self.captured_utc,
        }


class SyntheticFrameSource:
    """ZH: 合成帧源（仅用于容量核算/长记录测试，不写盘）：按帧率生成索引条目，不读真实文件。
    EN: Synthetic frame source (capacity accounting / long-record tests only, no disk writes): generates index entries at a frame rate; no real files read."""

    kind = "synthetic"

    def __init__(self, rows: int = 12, cols: int = 12, frames: int = 1000, *, rate_hz: float = 500.0,
                 start_unix_ns: int = 1_767_225_600_000_000_000, start_us: int = 0,
                 code_value: int = 10341, board: Optional[dict] = None, session: Optional[dict] = None,
                 calibration: Optional[dict] = None, name: str = "synthetic", sim: bool = True,
                 direction: str = "FWD", frame_index_base: int = 0):
        self.rows = int(rows)
        self.cols = int(cols)
        self.frames = int(frames)
        if self.rows <= 0 or self.cols <= 0 or self.frames < 0:
            raise CsvExportError("unsupported_record", "synthetic source needs rows>0, cols>0, frames>=0")
        self.rate_hz = float(rate_hz) if rate_hz and float(rate_hz) > 0 else 500.0
        self.start_unix_ns = int(start_unix_ns)
        self.start_us = int(start_us)
        self.code_value = int(code_value) & 0xFFFF
        self.data_len = 2 * self.rows * self.cols
        self.board = dict(board or {"key": "sim:SYN:0000", "model": 0xFF01, "alias": "synthetic",
                                    "source": "sim" if sim else "real", "board_id": "SIM"})
        self.session = dict(session or {"sid": 1, "boot": 1, "mode": 2, "single": False,
                                        "mhz_req": int(self.rate_hz * 1000), "mhz_ack": int(self.rate_hz * 1000),
                                        "direction": "FWD" if str(direction).upper() != "REV" else "REV",
                                        "direction_code": 2 if str(direction).upper() == "REV" else 1,
                                        "owner_port": "sim", "started_utc": format_iso_utc_ns(self.start_unix_ns)})
        self.calibration = calibration
        self.name = name
        self.record_id = "synthetic"
        self.sim = bool(sim)
        self.direction = _direction_of(self.session, self.board)
        self.incomplete = False
        self.frame_index_base = int(frame_index_base)
        self.source_kind_label = "synthetic"
        self.manifest = {"schema": RECORDING_SCHEMA, "status": "complete", "board": self.board,
                         "session": self.session, "calibration": self.calibration,
                         "info_by_role": {"1": {"rows": self.rows, "cols": self.cols, "data_len": self.data_len}},
                         "counts": {"frames": self.frames, "temp_events": 0},
                         "created_utc": format_iso_utc_ns(self.start_unix_ns)}
        self.path = None
        self.source_dir = None
        self.index_warnings = []
        self._codes = np.full(self.rows * self.cols, self.code_value, dtype=np.uint16)
        self._step_mono_ns = int(round(1_000_000_000.0 / self.rate_hz))
        self._step_us = int(round(1_000_000.0 / self.rate_hz))

    def check_unchanged(self, stage: str = "") -> None:
        return

    def iter_index(self) -> Iterator[IndexEntry]:
        step = self._step_mono_ns
        step_us = self._step_us
        for i in range(self.frames):
            idx = self.frame_index_base + i
            mono = self.start_unix_ns + i * step
            us = (self.start_us + i * step_us) & 0xFFFFFFFF
            yield IndexEntry(i=idx, seq=idx, us=us, recv_mono_ns=mono, recv_unix_ns=mono,
                             offset=i * (self.data_len + 18), length=self.data_len + 18)

    def read_codes(self, entry: IndexEntry) -> np.ndarray:
        return self._codes.copy()

    def iter_temps(self) -> Iterator[dict]:
        return
        yield  # pragma: no cover

    def temperature_available(self) -> bool:
        return False

    def close(self) -> None:
        return

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def summary(self) -> dict:
        return {
            "kind": self.kind, "name": sanitize_free_text(self.name, limit=160), "sim": bool(self.sim),
            "record_id": "synthetic", "geometry": {"rows": int(self.rows), "cols": int(self.cols)},
            "direction": self.direction, "board": _public_board(self.board),
            "session": _public_session(self.session), "calibration": _calibration_summary(self.calibration),
            "status": "complete", "incomplete": False,
            "created_utc": format_iso_utc_ns(self.start_unix_ns), "ended_utc": None,
            "started_utc": self.session.get("started_utc"), "manifest_frames": self.frames,
            "temperature_available": False, "source_kind_label": "synthetic",
        }


# ---------------------------------------------------------------------------
# Source factories | ZH: 来源工厂
# ---------------------------------------------------------------------------
def open_record_source(path, *, allow_incomplete: bool = False) -> RecordingSource:
    """ZH: 打开正式记录目录为只读导出源；录制中拒绝（先结束录制或导出当前帧）；不完整记录需显式确认。
    EN: Open a formal record directory as a read-only export source; refuses while recording; incomplete records need explicit acknowledgement."""
    p = Path(path)
    if p.is_file():
        p = p.parent
    if not p.is_dir():
        raise CsvExportError("source_missing", f"record directory not found: {p}")
    mp = p / "manifest.json"
    if not mp.is_file():
        raise CsvExportError("source_missing", f"manifest.json not found in {p}")
    for fname in ("frames.bin", "index.jsonl"):
        if not (p / fname).is_file():
            raise CsvExportError("source_missing", f"{fname} not found in {p}")
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CsvExportError("unsupported_record", f"cannot read manifest.json: {exc}")
    if not isinstance(manifest, dict) or str(manifest.get("schema") or "") != RECORDING_SCHEMA:
        raise CsvExportError("unsupported_record", f"unsupported recording schema {manifest.get('schema') if isinstance(manifest, dict) else None!r}")
    status = str(manifest.get("status") or "")
    recovery = manifest.get("recovery") or {}
    in_progress = status == "recording" or bool(recovery.get("in_progress", False))
    if in_progress:
        raise CsvExportError("recording_in_progress",
                             "recording is still being written; end recording first or export the current frame",
                             {"status": status})
    incomplete = status == "incomplete" or bool(manifest.get("incomplete"))
    if incomplete and not allow_incomplete:
        raise CsvExportError("record_incomplete_ack_required",
                             "record is marked incomplete/interrupted; explicit acknowledgement is required",
                             {"status": status})
    record_id = ""
    store_meta = p / "store.json"
    if store_meta.is_file():
        try:
            pd = json.loads(store_meta.read_text(encoding="utf-8"))
            record_id = str(pd.get("recording_id") or "")
        except Exception:
            record_id = ""
    if not record_id:
        record_id = str(manifest.get("recording_id") or "")
    return RecordingSource(p, kind="formal_record", manifest=manifest, name=p.name, record_id=record_id,
                           incomplete=incomplete, source_kind_label="formal_record")


def open_draft_source(store, draft_id: str, *, allow_incomplete: bool = False) -> RecordingSource:
    """ZH: 打开已结束、已整理的本机草稿为只读源；绝不发布/改动草稿；录制中/整理中/保存中/已放弃/空草稿拒绝。
    EN: Open a finished, organized local draft as a read-only source without publishing/changing it; active/saving/discarded/empty drafts are refused."""
    try:
        import arrayreader.recording_store as RS
    except Exception:  # pragma: no cover - package-relative fallback
        from . import recording_store as RS
    did = str(draft_id or "")
    try:
        d = store.load_draft(did)
    except Exception as exc:
        raise CsvExportError("draft_not_found", f"draft {did!r} not found: {exc}")
    state = str(getattr(d, "state", "") or "")
    active_states = getattr(RS, "ACTIVE_STATES", ("recording", "organizing", "saving"))
    if state in active_states:
        raise CsvExportError("draft_in_progress",
                             "draft is still recording/organizing/saving; end recording first or export the current frame",
                             {"draft_id": did, "state": state})
    if state == getattr(RS, "STATE_EMPTY", "empty"):
        raise CsvExportError("empty_source", "draft has no frames to export", {"draft_id": did})
    if state not in (getattr(RS, "STATE_READY", "ready"), getattr(RS, "STATE_INTERRUPTED", "interrupted")):
        raise CsvExportError("draft_not_available", f"draft state {state!r} cannot be exported",
                             {"draft_id": did, "state": state})
    ddir = Path(d.directory) if d.directory else Path(store.draft_dir(did))
    mp = ddir / "manifest.json"
    if not mp.is_file():
        raise CsvExportError("draft_not_ready", "draft manifest is missing", {"draft_id": did})
    for fname in ("frames.bin", "index.jsonl"):
        if not (ddir / fname).is_file():
            raise CsvExportError("draft_not_ready", f"draft {fname} is missing", {"draft_id": did})
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CsvExportError("draft_not_ready", f"cannot read draft manifest: {exc}")
    if not isinstance(manifest, dict) or str(manifest.get("schema") or "") != RECORDING_SCHEMA:
        raise CsvExportError("unsupported_record", "draft manifest has unsupported schema")
    recovery = manifest.get("recovery") or {}
    meta_incomplete = bool(getattr(d, "incomplete", False)) or state == getattr(RS, "STATE_INTERRUPTED", "interrupted")
    manifest_incomplete = str(manifest.get("status") or "") != "complete" or bool(recovery.get("in_progress", False))
    incomplete = meta_incomplete or manifest_incomplete
    if incomplete and not allow_incomplete:
        raise CsvExportError("draft_incomplete_ack_required",
                             "draft is interrupted/incomplete; explicit acknowledgement is required",
                             {"draft_id": did, "state": state, "incomplete": True})
    if state == getattr(RS, "STATE_READY", "ready") and str(manifest.get("status") or "") == "recording":
        raise CsvExportError("draft_in_progress", "draft is still being written", {"draft_id": did})
    meta_path = Path(store.meta_dir) / f"{did}.json"
    name = str(getattr(d, "suggested_name", "") or getattr(d, "name_hint", "") or getattr(d, "label", "") or did)
    src = RecordingSource(ddir, kind="draft", manifest=manifest, name=name,
                          record_id=str(getattr(d, "recording_id", "") or ""),
                          draft_meta_path=meta_path, draft_id=did, incomplete=incomplete,
                          source_kind_label="draft")
    src.draft_state = state
    return src


def _open_draft_for_source(store_or_path, draft_id: str = "", **kw) -> RecordingSource:
    "ZH: 兼容便捷入口：可传 RecordingStore 或草稿目录路径。 EN: Convenience entry: accepts a RecordingStore or a draft directory path."
    if hasattr(store_or_path, "load_draft"):
        return open_draft_source(store_or_path, draft_id, **kw)
    # directory path pointing inside drafts workspace: build a minimal store rooted at workspace
    from . import recording_store as RS
    p = Path(store_or_path)
    ws = p.parent.parent if p.parent.name == "drafts" else p.parent
    store = RS.RecordingStore(workspace_root=ws)
    return open_draft_source(store, draft_id or p.name, **kw)


def make_current_frame_source(codes, **kwargs) -> CurrentFrameSource:
    return CurrentFrameSource(codes, **kwargs)


def default_export_name(source_info: dict, content: str = "full_array", *, when: Optional[float] = None,
                        output_geometry: Optional[dict] = None, coordinate_space: Optional[str] = None,
                        mapping_present: bool = False) -> str:
    """ZH: 默认导出名：记录名_板卡_行列_方向[_SIM]_本地开始时间_内容；时间取自记录开始（UTC 换本地），时区说明写入元数据。
    EN: Default export name: record_board_geometry_direction[_SIM]_local-start-time_content; time derived from record start (UTC to local), timezone documented in metadata."""
    info = dict(source_info or {})
    rec = sanitize_free_text(info.get("name") or "record", limit=40)
    geom = info.get("geometry") or {}
    rows = int(geom.get("rows") or info.get("rows") or 0)
    cols = int(geom.get("cols") or info.get("cols") or 0)
    board = info.get("board") or {}
    board_id = str(board.get("board_id") or board.get("model_label") or "")
    if not board_id:
        key = str(board.get("key") or "")
        if ":" in key:
            parts = key.split(":")
            board_id = parts[1] if len(parts) > 1 else "BOARD"
        else:
            board_id = "BOARD"
    board_id = _sanitize_filename_component(board_id.upper(), "BOARD", limit=16)
    direction = str(info.get("direction") or "FWD").upper()
    if direction not in ("FWD", "REV"):
        direction = "FWD"
    sim = bool(info.get("sim"))
    # start timestamp: record start (created_utc / started_utc) converted to local time; fallback to now.
    start_dt = None
    for key in ("started_utc", "created_utc"):
        raw = info.get(key)
        if not raw:
            continue
        try:
            text = str(raw).strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            start_dt = datetime.fromisoformat(text).astimezone()
            break
        except Exception:
            continue
    if start_dt is None:
        start_dt = datetime.fromtimestamp(when if when is not None else time.time()).astimezone()
    stamp = start_dt.strftime("%Y%m%d_%H%M%S")
    token = {"full_array": "fullarray", "points": "points", "range": "range", "frame": "frame",
             "temperature": "temperature"}.get(str(content), "data")
    out_rows = int((output_geometry or {}).get("rows") or rows)
    out_cols = int((output_geometry or {}).get("cols") or cols)
    parts = [rec, board_id]
    if out_rows > 0 and out_cols > 0:
        if (out_rows, out_cols) != (rows, cols):
            parts.append(f"{rows}x{cols}to{out_rows}x{out_cols}")
        else:
            parts.append(f"{out_rows}x{out_cols}")
    parts.append(direction)
    if str(coordinate_space or "") == "board_diagnostic":
        parts.append("boarddiag")
    if sim:
        parts.append("SIM")
    parts.append(stamp)
    parts.append(token)
    base = "_".join(p for p in parts if p)
    if len(base) > 120:
        base = base[:120].rstrip("_ .")
    return base


def suggest_available_name(parent, name: str, *, limit: int = 500) -> str:
    "ZH: 冲突时建议不重复的名称（name_2, name_3…），同时避开 .csv/.metadata.json/同名目录。 EN: Suggest a non-conflicting name (name_2, name_3...) avoiding .csv/.metadata.json/same-named directory."
    p = Path(parent)
    base = str(name or "").strip()
    if base.lower().endswith(".csv"):
        base = base[:-4]
    cand = base
    for k in range(2, limit + 1):
        if not _target_any_exists(p, cand):
            return cand
        cand = f"{base}_{k}"
    return f"{base}_{uuid.uuid4().hex[:6]}"


def _target_any_exists(parent: Path, name: str) -> bool:
    return ((parent / f"{name}.csv").exists() or (parent / f"{name}.metadata.json").exists()
            or (parent / name).exists())

__all__ = [
    "SCHEMA", "EXCEL_MAX_ROWS", "EXCEL_MAX_COLUMNS", "DEFAULT_MAX_CHUNK_BYTES", "DEFAULT_MAX_CHUNK_ROWS",
    "SPACE_MARGIN_RATIO", "FRAME_KEYS", "UNWRAPPED_KEY", "MEASURE_ORDER", "TEMP_COLUMNS",
    "QUALITY_DEFINITIONS", "TIME_DEFINITIONS", "CONTENTS", "LAYOUTS", "RANGE_MODES", "EXTRACT_MODES",
    "CsvExportError", "ChunkPolicy", "ExtractionSpec", "RangeSpec", "Selection", "ExportHooks",
    "IndexEntry", "RecordingSource", "CurrentFrameSource", "SyntheticFrameSource", "PressureModel",
    "format_ohm", "format_pressure", "format_rel_seconds", "format_iso_utc_ns", "format_hms",
    "parse_time_text", "parse_time_ns", "coord_width", "format_cell_ref", "parse_cell_refs",
    "sanitize_free_text", "csv_escape", "default_export_name", "suggest_available_name",
    "open_record_source", "open_draft_source", "make_current_frame_source",
]

# ---------------------------------------------------------------------------
# Selection streaming | ZH: 流式选择器
# ---------------------------------------------------------------------------
class _RangeSelector:
    """ZH: 按范围（all/time/frames/last/duration）与抽取（every_n/every_dt）流式选择索引条目，
    同时统计缺帧（seq 跳变，仅范围命中帧之间）、相同时间戳与非匀速；设备 32 位微秒回绕按整段记录解卷。
    EN: Streams index entries through range (all/time/frames/last/duration) and extraction
    (every_n/every_dt), tracking seq gaps (range hits only), identical timestamps and non-uniform time,
    and unwrapping the 32-bit device microsecond counter over the whole record."""

    def __init__(self, range_spec, base_ns: int, *, content: str = "full_array",
                 frame_index: Optional[int] = None, window_start_ns: Optional[int] = None,
                 extraction: Optional[ExtractionSpec] = None, extract_t0_ns: Optional[int] = None):
        self.spec = range_spec.normalized() if isinstance(range_spec, RangeSpec) else RangeSpec.from_dict(range_spec).normalized()
        self.base_ns = int(base_ns)
        self.content = str(content)
        self.frame_index = frame_index
        self.mode = self.spec.mode
        self.window_start_ns = window_start_ns
        self.extraction = (extraction or ExtractionSpec()).normalized()
        self.extract_dt_ns = (int(round(float(self.extraction.dt_s) * 1e9)) if self.extraction.mode == "every_dt" else None)
        self.extract_t0_ns = extract_t0_ns
        self.start_ns = 0
        self.end_ns = None
        self.end_inclusive = True
        self.start_frame = 0
        self.end_frame = 0
        if self.mode == "time":
            self.start_ns = int(round(float(self.spec.start_s or 0.0) * 1e9))
            self.end_ns = int(round(float(self.spec.end_s) * 1e9)) if self.spec.end_s is not None else None
            self.end_inclusive = bool(self.spec.end_inclusive) or self.end_ns is None
        elif self.mode == "duration":
            self.start_ns = int(round(float(self.spec.start_s or 0.0) * 1e9))
            self.end_ns = self.start_ns + int(round(float(self.spec.duration_s) * 1e9))
            self.end_inclusive = bool(self.spec.end_inclusive)
        elif self.mode == "frames":
            self.start_frame = int(self.spec.start_frame)
            self.end_frame = int(self.spec.end_frame)
        self._prev_us = None
        self._unwrap_us = 0
        self.total_seen = 0
        self.range_hits = 0
        self.output_hits = 0
        self.range_first = None
        self.range_last = None
        self.output_first = None
        self.output_last = None
        self.seq_gaps = 0
        self.missing_frames = 0
        self.identical_timestamps = 0
        self.nonuniform = False
        self.first_rel_ns = None
        self.last_rel_ns = None
        self._prev_range_seq = None
        self._prev_range_rel = None
        self._prev_range_dt = None
        self._last_bucket = None
        self._stop_after = None
        if self.content == "frame":
            self._stop_after = int(frame_index) if frame_index is not None else None

    def _in_range(self, entry, rel_ns: int) -> bool:
        if self.content == "frame":
            return entry.i == self.frame_index
        mode = self.mode
        if mode == "all":
            return True
        if mode == "frames":
            return self.start_frame <= entry.i <= self.end_frame
        if mode == "last":
            return self.window_start_ns is not None and rel_ns >= self.window_start_ns
        if mode in ("time", "duration"):
            if rel_ns < self.start_ns:
                return False
            if self.end_ns is None:
                return True
            return rel_ns <= self.end_ns if self.end_inclusive else rel_ns < self.end_ns
        return True

    def feed(self, entry):
        "ZH: 送入一个索引条目；命中时返回 {entry, rel_ns, unwrap_us}，否则 None。 EN: Feed one index entry; returns {entry, rel_ns, unwrap_us} when selected, else None."
        self.total_seen += 1
        us = int(entry.us) & 0xFFFFFFFF
        if self._prev_us is None:
            self._prev_us = us
            self._unwrap_us = 0
        else:
            delta = (us - self._prev_us) & 0xFFFFFFFF
            if delta >= 0x80000000:
                delta -= 0x100000000
            self._unwrap_us += delta
            self._prev_us = us
        rel_ns = int(entry.recv_mono_ns) - self.base_ns
        if self.first_rel_ns is None:
            self.first_rel_ns = rel_ns
        self.last_rel_ns = rel_ns
        if not self._in_range(entry, rel_ns):
            return None
        if self.range_first is None:
            self.range_first = entry
        else:
            delta_seq = int(entry.seq) - int(self._prev_range_seq)
            if delta_seq != 1:
                self.seq_gaps += 1
                if delta_seq > 1:
                    self.missing_frames += delta_seq - 1
            if rel_ns == self._prev_range_rel:
                self.identical_timestamps += 1
            dt = rel_ns - self._prev_range_rel
            if self._prev_range_dt is None:
                self._prev_range_dt = dt
            elif dt != self._prev_range_dt:
                self.nonuniform = True
            if dt < 0:
                self.nonuniform = True
        self.range_hits += 1
        self.range_last = entry
        self._prev_range_seq = entry.seq
        self._prev_range_rel = rel_ns
        selected = True
        ext = self.extraction
        if self.content == "frame" or ext.mode == "none":
            selected = True
        elif ext.mode == "every_n":
            selected = ((self.range_hits - 1) % int(ext.every_n)) == 0
        elif ext.mode == "every_dt":
            if self.extract_t0_ns is None:
                self.extract_t0_ns = rel_ns
            bucket = (rel_ns - self.extract_t0_ns) // self.extract_dt_ns
            if self._last_bucket is None or bucket > self._last_bucket:
                selected = True
                self._last_bucket = bucket
            else:
                selected = False
        if not selected:
            return None
        self.output_hits += 1
        self.output_first = self.output_first or entry
        self.output_last = entry
        return {"entry": entry, "rel_ns": rel_ns, "unwrap_us": self._unwrap_us}

    def should_stop(self, entry) -> bool:
        "ZH: 帧范围/单帧模式可在越过终点后提前停止读取索引。 EN: Frame-range / single-frame modes may stop reading the index after the end."
        if self.content == "frame" and self._stop_after is not None:
            return entry.i >= self._stop_after
        if self.content != "frame" and self.mode == "frames":
            return entry.i >= self.end_frame
        return False


def _chain_first(first, rest):
    yield first
    for item in rest:
        yield item


def _prepass_frames(source) -> tuple:
    "ZH: 遍历索引获得总帧数与最后一帧相对首帧纳秒（用于 last-N 范围/温度）。 EN: Scan the index for total frames and last-frame relative ns (used by last-N ranges/temperature)."
    count = 0
    base = None
    last_rel = 0
    for entry in source.iter_index():
        if base is None:
            base = int(entry.recv_mono_ns)
        count += 1
        last_rel = int(entry.recv_mono_ns) - base
    return count, last_rel


def _iter_selected(source, plan) -> Iterator[dict]:
    "ZH: 导出/抽样时按计划的解析参数重放同一确定性选择，逐帧产出 {entry, rel_ns, unwrap_us}。 EN: Replay the deterministic selection from resolved plan parameters, yielding {entry, rel_ns, unwrap_us}."
    ctx = plan.export_ctx
    sel = Selection.from_dict(plan.selection)
    extraction = ExtractionSpec.from_dict(plan.extraction)
    selector = _RangeSelector(sel.range, int(ctx["base_ns"]), content=sel.content,
                              frame_index=ctx.get("target_frame_index"),
                              window_start_ns=ctx.get("window_start_ns"),
                              extraction=extraction, extract_t0_ns=ctx.get("extract_t0_ns"))
    for entry in source.iter_index():
        hit = selector.feed(entry)
        if hit is not None:
            yield hit
        if selector.should_stop(entry):
            break


def _temp_in_range(range_spec: RangeSpec, rel_ns: int, window_start_ns: Optional[int]) -> bool:
    mode = range_spec.mode
    if mode == "all":
        return True
    if mode == "last":
        return window_start_ns is not None and rel_ns >= window_start_ns
    start_ns = int(round(float(range_spec.start_s or 0.0) * 1e9))
    if rel_ns < start_ns:
        return False
    if mode == "duration":
        end_ns = start_ns + int(round(float(range_spec.duration_s) * 1e9))
        return rel_ns <= end_ns if range_spec.end_inclusive else rel_ns < end_ns
    if range_spec.end_s is None:
        return True
    end_ns = int(round(float(range_spec.end_s) * 1e9))
    return rel_ns <= end_ns if range_spec.end_inclusive else rel_ns < end_ns


def _iter_selected_events(source, plan) -> Iterator[dict]:
    "ZH: 重放温度事件范围选择，产出 {event, rel_ns, event_index}。 EN: Replay temperature event range selection, yielding {event, rel_ns, event_index}."
    ctx = plan.export_ctx
    sel = Selection.from_dict(plan.selection)
    range_spec = sel.range.normalized()
    base_ns = int(ctx["base_ns"])
    window_start_ns = ctx.get("window_start_ns")
    idx = -1
    for ev in source.iter_temps():
        idx += 1
        recv = ev.get("recv_mono_ns")
        try:
            rel_ns = (int(recv) - base_ns) if recv is not None else 0
        except (TypeError, ValueError):
            rel_ns = 0
        if _temp_in_range(range_spec, rel_ns, window_start_ns):
            yield {"event": ev, "rel_ns": rel_ns, "event_index": idx}

# ---------------------------------------------------------------------------
# Sensor-on-board mapping & recording context | ZH: 大板接小阵列映射与录制上下文
# ---------------------------------------------------------------------------
_LOCAL_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]|^\\\\|^/(?:home|Users|tmp|var|mnt|media|private)/", re.I)


def _looks_like_local_path(text) -> bool:
    try:
        return bool(_LOCAL_PATH_RE.match(str(text or "").strip()))
    except Exception:
        return False


def _sanitize_ctx_obj(obj, depth: int = 0):
    "ZH: 递归清洗元数据快照：去个人路径/备注，保留数值、布尔与短标识；自由文本做公式注入中和。 EN: Recursively sanitise metadata snapshots: drop personal paths/notes, keep numbers/booleans/short ids; free text is formula-neutralised."
    if depth > 5:
        return "…"
    if isinstance(obj, dict):
        out = {}
        for k, v in list(obj.items())[:160]:
            key = str(k)
            kl = key.lower()
            if kl in ("path", "file", "filename", "local_path", "source_path", "source_file", "dir", "directory", "folder",
                      "user", "username", "notes", "note", "comment", "comments", "raw_path"):
                if kl == "path" and isinstance(v, dict):
                    pass  # path resistance parameters are data, not a filesystem path | ZH: 路径电阻参数是数据而非文件路径
                else:
                    continue
            if isinstance(v, str) and _looks_like_local_path(v):
                continue
            out[key] = _sanitize_ctx_obj(v, depth + 1)
        return out
    if isinstance(obj, (list, tuple)):
        return [_sanitize_ctx_obj(x, depth + 1) for x in list(obj)[:128]]
    if isinstance(obj, str):
        return sanitize_free_text(obj, limit=240)
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, (int, float)):
        try:
            if isinstance(obj, float) and not math.isfinite(obj):
                return None
        except Exception:
            pass
        return obj
    return sanitize_free_text(str(obj), limit=240)


def _looks_like_mapping(d) -> bool:
    return isinstance(d, dict) and any(k in d for k in ("sensor_row_to_board", "sensor_col_to_board", "row_to_sensor",
                                                       "col_to_sensor", "mapping_complete", "axis_swap"))


def _int_or_none(v):
    try:
        if v is None or isinstance(v, bool):
            return None
        return int(v)
    except (TypeError, ValueError):
        return None


def _norm_board_list(value, *, zero_based: bool = False):
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise CsvExportError("invalid_mapping", "mapping index list is not a list")
    out = []
    for item in value:
        if item is None:
            out.append(None)
            continue
        v = _int_or_none(item)
        if v is None:
            raise CsvExportError("invalid_mapping", f"mapping index {item!r} is not an integer")
        if zero_based:
            v += 1
        out.append(v)
    return out


def _invert_board_to_sensor(values, sensor_count: int, board_len: int):
    "ZH: 板端→传感器一基映射求逆为传感器→板端一基；重复/越界直接拒绝。 EN: Invert board-to-sensor 1-based mapping into sensor-to-board; duplicates/out-of-range are rejected."
    out = [None] * int(sensor_count)
    vals = list(values or [])
    if len(vals) != int(board_len):
        raise CsvExportError("invalid_mapping", f"board-to-sensor list length {len(vals)} != board size {board_len}")
    for bi, sv in enumerate(vals):
        if sv is None:
            continue
        s = _int_or_none(sv)
        if s is None or not (1 <= s <= sensor_count):
            raise CsvExportError("invalid_mapping", f"board channel {bi + 1} maps to invalid sensor index {sv!r}")
        if out[s - 1] is not None:
            raise CsvExportError("invalid_mapping", f"duplicate sensor index {s} in mapping")
        out[s - 1] = bi + 1
    return out


def _gather_sensor_context(source, injected=None):
    "ZH: 从注入适配器/manifest/components 收集映射与传感器上下文（兼容 WiringCandidate.to_dict() 与 sensor_context 包装）。 EN: Gather mapping & sensor context from an injected adapter/manifest/components (compatible with WiringCandidate.to_dict() and sensor_context wrappers)."
    manifest = getattr(source, "manifest", {}) or {}
    ctx = {}
    mapping_raw = None
    injected_flag = False
    mapping_source = "none"
    sources = []
    raw_injected = injected if injected is not None else getattr(source, "export_mapping", None)
    if raw_injected is not None:
        if hasattr(raw_injected, "to_dict"):
            try:
                raw_injected = raw_injected.to_dict()
            except Exception:
                raw_injected = None
        if isinstance(raw_injected, dict):
            injected_flag = True
            sources.append(("injected", raw_injected))
    for key in ("sensor_context", "export_sensor_context", "mapping_snapshot", "mapping", "wiring_map", "wiring", "sensor"):
        v = manifest.get(key)
        if isinstance(v, dict):
            sources.append((key, v))
    comp = manifest.get("components")
    if isinstance(comp, dict):
        for key in ("sensor_context", "mapping_snapshot", "mapping", "wiring_map", "wiring", "sensor", "sensor_profile"):
            v = comp.get(key)
            if isinstance(v, dict):
                sources.append(("components." + key, v))
    for label, item in sources:
        wrapper = isinstance(item.get("mapping"), dict)
        if wrapper:
            if mapping_raw is None:
                mapping_raw = item["mapping"]
                mapping_source = label + ".mapping" if not label.startswith("injected") else "injected"
            for k, v in item.items():
                if k in ("mapping", "sensor_context"):
                    continue
                ctx.setdefault(k, v)
        elif _looks_like_mapping(item):
            if mapping_raw is None:
                mapping_raw = item
                mapping_source = label
            for k in ("sensor", "profile", "sensor_profile", "wiring", "path", "path_params", "compensation", "curve", "rate",
                      "version", "name", "direction", "sensor_id"):
                if k in item and not isinstance(item[k], bool):
                    ctx.setdefault(k, item[k])
        else:
            for k, v in item.items():
                if k == "mapping" and isinstance(v, dict):
                    if mapping_raw is None:
                        mapping_raw = v
                        mapping_source = label + ".mapping" if not label.startswith("injected") else "injected"
                else:
                    ctx.setdefault(k, v)
    for k in ("sensor", "sensor_profile", "profile", "wiring", "path", "path_params", "compensation", "curve", "rate",
              "rate_config", "sensor_binding"):
        v = manifest.get(k)
        if isinstance(v, dict):
            ctx.setdefault(k, v)
    return ctx, mapping_raw, injected_flag, mapping_source


def _normalize_mapping(raw: dict, board_rows: int, board_cols: int, ctx: dict, injected: bool, mapping_source: str) -> dict:
    "ZH: 校验并归一化映射（支持 sensor_row_to_board/sensor_col_to_board 或 WiringCandidate 的 row_to_sensor/col_to_sensor + axis_swap）：双射、范围、维度、未接与未确定一致性。 EN: Validate/normalise a mapping (sensor_row_to_board/sensor_col_to_board or WiringCandidate row_to_sensor/col_to_sensor + axis_swap): bijection, ranges, dimensions, unused/undetermined consistency."
    raw = dict(raw or {})
    br = _int_or_none(raw.get("board_rows"))
    bc = _int_or_none(raw.get("board_cols"))
    for src_key in ("board_size", "board_raw_size"):
        if (br is None or bc is None) and isinstance(raw.get(src_key), dict):
            br = br if br is not None else _int_or_none(raw[src_key].get("rows"))
            bc = bc if bc is not None else _int_or_none(raw[src_key].get("cols"))
    br = board_rows if br is None else br
    bc = board_cols if bc is None else bc
    if br != board_rows or bc != board_cols:
        raise CsvExportError("invalid_mapping",
                             f"mapping board size {br}x{bc} does not match raw frame geometry {board_rows}x{board_cols}",
                             {"reason": "board_dimension_mismatch", "mapping_board": [br, bc], "raw_size": [board_rows, board_cols]})
    axis_swap = bool(raw.get("axis_swap", False))
    sensor = ctx.get("sensor") if isinstance(ctx.get("sensor"), dict) else {}
    sensor_size = raw.get("sensor_size") if isinstance(raw.get("sensor_size"), dict) else {}
    sr_n = _int_or_none(raw.get("sensor_rows")) or _int_or_none(sensor.get("rows")) or _int_or_none(sensor_size.get("rows"))
    sc_n = _int_or_none(raw.get("sensor_cols")) or _int_or_none(sensor.get("cols")) or _int_or_none(sensor_size.get("cols"))
    zero_based = bool(raw.get("zero_based", False))
    sr = raw.get("sensor_row_to_board")
    sc = raw.get("sensor_col_to_board")
    if sr is None and raw.get("row_to_sensor") is not None:
        r2s = list(raw.get("row_to_sensor") or [])
        c2s = list(raw.get("col_to_sensor") or [])
        r_vals = [int(x) for x in r2s if x is not None]
        c_vals = [int(x) for x in c2s if x is not None]
        if axis_swap:
            if sr_n is None:
                sr_n = max(c_vals) if c_vals else (len(r2s) or None)
            if sc_n is None:
                sc_n = max(r_vals) if r_vals else (len(c2s) or None)
        else:
            if sr_n is None:
                sr_n = max(r_vals) if r_vals else (len(r2s) or None)
            if sc_n is None:
                sc_n = max(c_vals) if c_vals else (len(c2s) or None)
        if sr_n is None or sc_n is None:
            raise CsvExportError("invalid_mapping", "cannot determine sensor dimensions from row_to_sensor/col_to_sensor")
        if axis_swap:
            sr = _invert_board_to_sensor(c2s, sr_n, bc)
            sc = _invert_board_to_sensor(r2s, sc_n, br)
        else:
            sr = _invert_board_to_sensor(r2s, sr_n, br)
            sc = _invert_board_to_sensor(c2s, sc_n, bc)
    else:
        sr = _norm_board_list(sr, zero_based=zero_based)
        sc = _norm_board_list(sc, zero_based=zero_based)
        if sr is None or sc is None:
            raise CsvExportError("invalid_mapping", "mapping needs sensor_row_to_board/sensor_col_to_board or row_to_sensor/col_to_sensor")
        if sr_n is None:
            sr_n = len(sr)
        if sc_n is None:
            sc_n = len(sc)
    sr_n = _int_or_none(sr_n)
    sc_n = _int_or_none(sc_n)
    if not sr_n or not sc_n or sr_n < 1 or sc_n < 1:
        raise CsvExportError("invalid_mapping", "sensor dimensions must be >= 1")
    if len(sr) != sr_n or len(sc) != sc_n:
        raise CsvExportError("invalid_mapping",
                             f"mapping list lengths ({len(sr)}, {len(sc)}) do not match sensor size {sr_n}x{sc_n}",
                             {"reason": "length_mismatch", "sensor_size": [sr_n, sc_n]})
    limit_sr = bc if axis_swap else br
    limit_sc = br if axis_swap else bc
    if sr_n > limit_sr or sc_n > limit_sc:
        raise CsvExportError("invalid_mapping",
                             f"sensor {sr_n}x{sc_n} exceeds board capacity on this axis (axis_swap={axis_swap}, board {br}x{bc})",
                             {"reason": "capacity_exceeded"})
    for label, values, limit in (("sensor_row_to_board", sr, limit_sr), ("sensor_col_to_board", sc, limit_sc)):
        seen = set()
        for v in values:
            if v is None:
                continue
            if not isinstance(v, int) or not (1 <= v <= limit):
                raise CsvExportError("invalid_mapping", f"{label} value {v!r} outside 1..{limit}", {"reason": "out_of_range"})
            if v in seen:
                raise CsvExportError("invalid_mapping", f"{label} has duplicate board index {v}", {"reason": "duplicate_channel"})
            seen.add(v)
    has_none = any(v is None for v in sr) or any(v is None for v in sc)
    complete = bool(raw.get("mapping_complete", True)) and not has_none
    if raw.get("mapping_complete") is False:
        complete = False
    used_rows_all = [v for v in (sc if axis_swap else sr) if v is not None]
    used_cols_all = [v for v in (sr if axis_swap else sc) if v is not None]
    used_board_rows = sorted(set(used_rows_all))
    used_board_cols = sorted(set(used_cols_all))
    explicit_unused_rows = _norm_board_list(raw.get("unused_board_rows"), zero_based=False)
    explicit_unused_cols = _norm_board_list(raw.get("unused_board_cols"), zero_based=False)
    explicit_undet_rows = _norm_board_list(raw.get("undetermined_board_rows"), zero_based=False) or []
    explicit_undet_cols = _norm_board_list(raw.get("undetermined_board_cols"), zero_based=False) or []
    if explicit_unused_rows is not None:
        if any(v is None or not (1 <= v <= br) for v in explicit_unused_rows):
            raise CsvExportError("invalid_mapping", "unused_board_rows contains invalid board row index")
        if set(explicit_unused_rows) & set(used_board_rows):
            raise CsvExportError("invalid_mapping", "unused_board_rows overlaps mapped board rows", {"reason": "unused_overlap"})
    if explicit_unused_cols is not None:
        if any(v is None or not (1 <= v <= bc) for v in explicit_unused_cols):
            raise CsvExportError("invalid_mapping", "unused_board_cols contains invalid board col index")
        if set(explicit_unused_cols) & set(used_board_cols):
            raise CsvExportError("invalid_mapping", "unused_board_cols overlaps mapped board cols", {"reason": "unused_overlap"})
    computed_unused_rows = [i for i in range(1, br + 1) if i not in set(used_board_rows)]
    computed_unused_cols = [i for i in range(1, bc + 1) if i not in set(used_board_cols)]
    if complete:
        if explicit_unused_rows is not None and set(explicit_unused_rows) != set(computed_unused_rows):
            raise CsvExportError("invalid_mapping", "declared unused_board_rows disagree with mapped channels", {"reason": "unused_mismatch"})
        if explicit_unused_cols is not None and set(explicit_unused_cols) != set(computed_unused_cols):
            raise CsvExportError("invalid_mapping", "declared unused_board_cols disagree with mapped channels", {"reason": "unused_mismatch"})
        if explicit_undet_rows or explicit_undet_cols:
            raise CsvExportError("invalid_mapping", "complete mapping must not declare undetermined channels", {"reason": "undetermined_on_complete"})
        unused_rows = computed_unused_rows
        unused_cols = computed_unused_cols
        undet_rows = []
        undet_cols = []
    else:
        unused_rows = sorted(set(explicit_unused_rows or []))
        unused_cols = sorted(set(explicit_unused_cols or []))
        undet_rows = sorted(set(explicit_undet_rows) | (set(range(1, br + 1)) - set(used_board_rows) - set(unused_rows)))
        undet_cols = sorted(set(explicit_undet_cols) | (set(range(1, bc + 1)) - set(used_board_cols) - set(unused_cols)))
    undet_sensor_rows = [i + 1 for i, v in enumerate(sr) if v is None]
    undet_sensor_cols = [i + 1 for i, v in enumerate(sc) if v is None]
    point_map = []
    if complete:
        for sr_i in range(sr_n):
            for sc_i in range(sc_n):
                if axis_swap:
                    brd_r = int(sc[sc_i]) - 1
                    brd_c = int(sr[sr_i]) - 1
                else:
                    brd_r = int(sr[sr_i]) - 1
                    brd_c = int(sc[sc_i]) - 1
                flat = brd_r * bc + brd_c
                if not (0 <= flat < br * bc):
                    raise CsvExportError("invalid_mapping", "mapped index outside raw frame")
                point_map.append(flat)
        if len(set(point_map)) != len(point_map):
            raise CsvExportError("invalid_mapping", "mapping is not one-to-one (duplicate sensor cell)", {"reason": "duplicate_cell"})
    version = raw.get("version") or raw.get("mapping_version") or raw.get("revision") or raw.get("preset_version") or ""
    name = raw.get("name") or raw.get("preset_name") or raw.get("label") or ""
    direction = raw.get("direction") or ctx.get("direction") or ""
    return {
        "board_rows": br, "board_cols": bc, "sensor_rows": sr_n, "sensor_cols": sc_n,
        "axis_swap": axis_swap, "sensor_row_to_board": list(sr), "sensor_col_to_board": list(sc),
        "used_board_rows": used_board_rows, "used_board_cols": used_board_cols,
        "unused_board_rows": list(unused_rows), "unused_board_cols": list(unused_cols),
        "undetermined_board_rows": list(undet_rows), "undetermined_board_cols": list(undet_cols),
        "undetermined_sensor_rows": undet_sensor_rows, "undetermined_sensor_cols": undet_sensor_cols,
        "complete": bool(complete), "point_map": point_map,
        "version": version, "name": name, "direction": direction,
        "injected": bool(injected), "mapping_source": mapping_source,
        "raw_mapping": raw,
    }


def _safe_rate(source) -> dict:
    "ZH: 采集速率快照（请求/确认 Hz，原始帧尺寸与线上字节数）。 EN: Acquisition rate snapshot (requested/ACK Hz, raw frame size and wire bytes)."
    session = getattr(source, "session", {}) or {}
    board_rows, board_cols = int(source.rows), int(source.cols)
    wire_bytes = 16 + 2 * board_rows * board_cols + 2
    def _hz(key):
        v = session.get(key)
        try:
            if v is None:
                return None
            return round(float(v) / 1000.0, 6)
        except (TypeError, ValueError):
            return None
    out = {"requested_hz": _hz("mhz_req"), "ack_hz": _hz("mhz_ack"), "mode": session.get("mode"),
           "raw_frame": {"rows": board_rows, "cols": board_cols, "wire_bytes": wire_bytes,
                         "note": "raw recorded frames remain at board size (e.g. 12x12 payload 288 B + header/CRC = 306 B); small-sensor output does not reduce scan/transfer rate"},
           "source": "recording manifest session (mhz_req/mhz_ack are milli-Hz)"}
    return out


class MappingResolution:
    "ZH: 解析后的导出坐标与映射上下文：输出几何、传感器→板端索引、未接/未确定通道、传感器/曲线/接线/路径/补偿/速率快照。 EN: Resolved export coordinate & mapping context: output geometry, sensor->board indices, unused/undetermined channels and sensor/curve/wiring/path/compensation/rate snapshots."

    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.warnings = list(kw.get("warnings") or [])
        if not hasattr(self, "mapping_complete"):
            self.mapping_complete = bool(kw.get("complete", False))

    def summary(self) -> dict:
        "ZH: 扁平映射摘要（供导出计划的 record.mapping 与 UI/测试使用）。 EN: Flat mapping summary (used by export record.mapping and UI/tests)."
        out = dict(self.mapping_meta)
        out.update({
            "sensor_context": self.sensor_context_meta,
            "coordinate_space": self.coordinate_space,
            "diagnostic": bool(self.diagnostic), "identity": bool(self.identity), "applied": bool(self.applied),
            "board_raw_size": {"rows": int(self.board_rows), "cols": int(self.board_cols)},
            "sensor_size": {"rows": int(self.sensor_rows), "cols": int(self.sensor_cols)},
            "output_size": {"rows": int(self.output_rows), "cols": int(self.output_cols)},
            "used_board_rows": list(self.used_board_rows), "used_board_cols": list(self.used_board_cols),
            "unused_board_rows": list(self.unused_board_rows), "unused_board_cols": list(self.unused_board_cols),
            "undetermined_board_rows": list(self.undetermined_board_rows),
            "undetermined_board_cols": list(self.undetermined_board_cols),
            "undetermined_sensor_rows": list(self.undetermined_sensor_rows),
            "undetermined_sensor_cols": list(self.undetermined_sensor_cols),
            "axis_swap": bool(self.axis_swap), "mapping_complete": bool(self.mapping_complete),
            "sensor_row_to_board": self.sensor_row_to_board, "sensor_col_to_board": self.sensor_col_to_board,
            "warnings": list(self.warnings),
        })
        return out


def _build_mapping_meta(board_rows: int, board_cols: int, sensor_rows: int, sensor_cols: int, output_rows: int, output_cols: int,
                        norm: Optional[dict], *, present: bool, injected: bool, mapping_source: str, coordinate_space: str,
                        diagnostic: bool, identity: bool, valid: bool, reason: str, ctx: dict, source) -> dict:
    rules = [
        "mapping is applied exactly once between raw board frames and output rows; REV frames are already logical and are never transposed again",
        "raw R16 codes and quality flags move with the same index; no value is recomputed or masked",
        "unused board channels are not bad points; mapped sensor points that decode invalid/reserved/saturated/over-range stay in place with ohm blank and a stable quality enum",
        "no silent mask/trim: sensor-coordinate output is the default when a mapping snapshot exists; raw board diagnostics require the explicit coordinate_space=board option",
    ]
    if present and norm is not None:
        meta = {
            "schema": MAPPING_SCHEMA, "present": True, "injected": bool(injected), "source": mapping_source,
            "version": sanitize_free_text(norm.get("version") or "", limit=120),
            "name": sanitize_free_text(norm.get("name") or "", limit=120),
            "direction": sanitize_free_text(norm.get("direction") or getattr(source, "direction", "") or "", limit=40),
            "coordinate_space": coordinate_space, "diagnostic": bool(diagnostic), "identity": bool(identity), "applied": bool(norm.get("complete") and not diagnostic),
            "valid": bool(valid), "reason": sanitize_free_text(reason, limit=200),
            "board_raw_size": {"rows": board_rows, "cols": board_cols},
            "sensor_size": {"rows": sensor_rows, "cols": sensor_cols},
            "output_size": {"rows": output_rows, "cols": output_cols},
            "axis_swap": bool(norm.get("axis_swap", False)),
            "mapping_complete": bool(norm.get("complete", False)),
            "sensor_row_to_board_1based": norm.get("sensor_row_to_board"),
            "sensor_col_to_board_1based": norm.get("sensor_col_to_board"),
            "used_board_rows_1based": list(norm.get("used_board_rows") or []),
            "used_board_cols_1based": list(norm.get("used_board_cols") or []),
            "unused_board_rows_1based": list(norm.get("unused_board_rows") or []),
            "unused_board_cols_1based": list(norm.get("unused_board_cols") or []),
            "undetermined_board_rows_1based": list(norm.get("undetermined_board_rows") or []),
            "undetermined_board_cols_1based": list(norm.get("undetermined_board_cols") or []),
            "undetermined_sensor_rows_1based": list(norm.get("undetermined_sensor_rows") or []),
            "undetermined_sensor_cols_1based": list(norm.get("undetermined_sensor_cols") or []),
            "rules": rules,
            "raw_mapping_snapshot": _sanitize_ctx_obj(norm.get("raw_mapping") or {}),
        }
        return meta
    return {
        "schema": MAPPING_SCHEMA, "present": bool(present), "injected": bool(injected), "source": mapping_source,
        "version": "", "name": "", "direction": getattr(source, "direction", "") or "",
        "coordinate_space": coordinate_space, "diagnostic": bool(diagnostic), "identity": bool(identity), "applied": False,
        "valid": bool(valid), "reason": sanitize_free_text(reason, limit=240),
        "board_raw_size": {"rows": board_rows, "cols": board_cols},
        "sensor_size": {"rows": sensor_rows, "cols": sensor_cols},
        "output_size": {"rows": output_rows, "cols": output_cols},
        "axis_swap": False, "mapping_complete": False if present else True,
        "sensor_row_to_board_1based": None if present else list(range(1, board_rows + 1)),
        "sensor_col_to_board_1based": None if present else list(range(1, board_cols + 1)),
        "used_board_rows_1based": None if present else list(range(1, board_rows + 1)),
        "used_board_cols_1based": None if present else list(range(1, board_cols + 1)),
        "unused_board_rows_1based": [], "unused_board_cols_1based": [],
        "undetermined_board_rows_1based": [], "undetermined_board_cols_1based": [],
        "undetermined_sensor_rows_1based": [], "undetermined_sensor_cols_1based": [],
        "rules": rules,
        "note": "no mapping snapshot recorded in the source; output uses raw board logical coordinates (sensor == board)" if not present else "mapping snapshot could not be validated; raw diagnostics still available",
        "raw_mapping_snapshot": _sanitize_ctx_obj(norm.get("raw_mapping") or {}) if norm is not None else None,
    }


def resolve_export_mapping(source, coordinate_space: str = "sensor", injected=None) -> MappingResolution:
    """ZH: 解析导出坐标空间与映射/传感器上下文：默认 sensor（有映射时按传感器坐标输出，未接通道被排除且不标为坏点；
    无映射时按板端原始坐标）；显式 board 为板端诊断导出（原始 12×12 全部通道，含未接原始读数）。
    映射未完成/重复/越界/维度不符时默认 sensor 明确报错，不静默回退；board 诊断仍可导出并记录未确定/未接通道。
    EN: Resolve export coordinate space and mapping/sensor context. Default sensor: when a mapping snapshot exists,
    output sensor coordinates (unused channels excluded, never marked bad); without a mapping, raw board coordinates.
    Explicit board = board diagnostic (raw 12x12 all channels including unused raw readings). Incomplete/duplicate/
    out-of-range/dimension-mismatch mappings raise for sensor output instead of silently falling back; board
    diagnostics remain exportable and record undetermined/unused channels."""
    space = str(coordinate_space or "sensor")
    if space not in COORDINATE_SPACES:
        raise CsvExportError("invalid_coordinate_space", f"unknown coordinate space {space!r}; use sensor or board")
    board_rows, board_cols = int(source.rows), int(source.cols)
    ctx, mapping_raw, injected_flag, mapping_source = _gather_sensor_context(source, injected)
    norm = None
    valid = True
    reason = ""
    if mapping_raw is not None:
        try:
            norm = _normalize_mapping(mapping_raw, board_rows, board_cols, ctx, injected_flag, mapping_source)
        except CsvExportError as exc:
            if space != "board":
                raise
            valid = False
            reason = f"{exc.code}: {exc.message}"
            norm = None
    present = mapping_raw is not None
    # sensor context pieces | ZH: 传感器上下文片段
    sensor_meta = _sanitize_ctx_obj(ctx.get("sensor") or ctx.get("sensor_info") or {}) if isinstance(ctx.get("sensor") or ctx.get("sensor_info") or {}, dict) else {}
    if not sensor_meta and present:
        sensor_meta = {"rows": int((norm or {}).get("sensor_rows") or board_rows), "cols": int((norm or {}).get("sensor_cols") or board_cols)}
    profile_meta = _sanitize_ctx_obj(ctx.get("profile") or ctx.get("sensor_profile") or {})
    calibration = getattr(source, "calibration", None)
    curve_summary = _calibration_summary(calibration)
    curve_meta = {"present": bool(curve_summary.get("present")), "sensor_id": curve_summary.get("sensor_id", ""),
                  "version": curve_summary.get("version", ""), "method": curve_summary.get("method"),
                  "direction": curve_summary.get("direction", ""), "point_count": curve_summary.get("point_count", 0),
                  "source": "recording-time calibration snapshot"}
    if isinstance(ctx.get("curve"), dict):
        extra_curve = _sanitize_ctx_obj(ctx.get("curve"))
        if isinstance(extra_curve, dict):
            for k, v in extra_curve.items():
                curve_meta.setdefault(k, v)
    wiring_meta = _sanitize_ctx_obj(ctx.get("wiring") or ctx.get("wiring_preset") or {})
    if not wiring_meta and present:
        wiring_meta = {"mapping_version": sanitize_free_text((norm or {}).get("version") or "", limit=120),
                       "mapping_name": sanitize_free_text((norm or {}).get("name") or "", limit=120),
                       "source": mapping_source}
    path_meta = _sanitize_ctx_obj(ctx.get("path") or ctx.get("path_params") or {})
    if not path_meta:
        path_meta = {"present": False, "note": "no external cable/adapter/contact/path resistance parameters recorded in the source snapshot"}
    comp_raw = _sanitize_ctx_obj(ctx.get("compensation") or {})
    comp = dict(comp_raw) if isinstance(comp_raw, dict) else {}
    comp_enabled_snapshot = bool(comp.get("enabled", False))
    comp.update({"enabled": bool(comp_enabled_snapshot), "applied": False,
                 "exported_resistance": "raw R16 code decoded through R16 LUT to ohm; no line/path compensation subtracted",
                 "model": comp.get("model"), "version": comp.get("version"),
                 "note": "derived/compensated resistance is never produced here; if the source snapshot records compensation it is reported but raw resistance is exported unchanged",
                 "snapshot_present": bool(comp_raw)})
    rate = _safe_rate(source)
    if isinstance(ctx.get("rate"), dict):
        rate_extra = _sanitize_ctx_obj(ctx.get("rate"))
        if isinstance(rate_extra, dict):
            for k, v in rate_extra.items():
                rate.setdefault(k, v)
    unused_rows = list((norm or {}).get("unused_board_rows") or [])
    unused_cols = list((norm or {}).get("unused_board_cols") or [])
    undet_rows = list((norm or {}).get("undetermined_board_rows") or [])
    undet_cols = list((norm or {}).get("undetermined_board_cols") or [])
    undet_sr = list((norm or {}).get("undetermined_sensor_rows") or [])
    undet_sc = list((norm or {}).get("undetermined_sensor_cols") or [])
    used_rows = list((norm or {}).get("used_board_rows") or [])
    used_cols = list((norm or {}).get("used_board_cols") or [])
    if norm is None:
        if present:
            unused_rows = _norm_board_list_raw(mapping_raw.get("unused_board_rows"))
            unused_cols = _norm_board_list_raw(mapping_raw.get("unused_board_cols"))
            undet_rows = _norm_board_list_raw(mapping_raw.get("undetermined_board_rows"))
            undet_cols = _norm_board_list_raw(mapping_raw.get("undetermined_board_cols"))
        else:
            used_rows = list(range(1, board_rows + 1))
            used_cols = list(range(1, board_cols + 1))
    warnings = []
    if space == "sensor":
        if present and norm is not None:
            if not norm["complete"]:
                raise CsvExportError("mapping_incomplete",
                                     "mapping snapshot has undetermined channels; complete the mapping or explicitly choose board diagnostic export",
                                     {"undetermined_sensor_rows": undet_sr, "undetermined_sensor_cols": undet_sc,
                                      "undetermined_board_rows": undet_rows, "undetermined_board_cols": undet_cols,
                                      "unused_board_rows": unused_rows, "unused_board_cols": unused_cols})
            output_rows, output_cols = int(norm["sensor_rows"]), int(norm["sensor_cols"])
            sensor_rows, sensor_cols = output_rows, output_cols
            effective = "sensor"
            diagnostic = False
            identity = False
            applied = True
            point_map = list(norm["point_map"])
            complete = True
        else:
            output_rows, output_cols = board_rows, board_cols
            sensor_rows, sensor_cols = board_rows, board_cols
            effective = "sensor_identity"
            diagnostic = False
            identity = True
            applied = False
            point_map = list(range(board_rows * board_cols))
            complete = True
            used_rows = list(range(1, board_rows + 1))
            used_cols = list(range(1, board_cols + 1))
            unused_rows, unused_cols, undet_rows, undet_cols = [], [], [], []
    else:
        output_rows, output_cols = board_rows, board_cols
        sensor_rows = int((norm or {}).get("sensor_rows") or board_rows)
        sensor_cols = int((norm or {}).get("sensor_cols") or board_cols)
        if present:
            effective = "board_diagnostic"
            diagnostic = True
            identity = False
            applied = False
            point_map = list(range(board_rows * board_cols))
            complete = bool(norm.get("complete")) if norm is not None else False
            warnings.append({"code": "board_diagnostic_export",
                             "detail": f"explicit board diagnostic export: raw board {board_rows}x{board_cols} coordinates ({board_rows * board_cols} points); unmapped channels are included as raw readings and are NOT sensor bad points"})
            if norm is None or not complete:
                warnings.append({"code": "mapping_incomplete_board_diagnostic",
                                 "detail": "mapping snapshot is incomplete/invalid; board diagnostic export records undetermined/unused channels without trimming them"})
        else:
            effective = "board_identity"
            diagnostic = True
            identity = True
            applied = False
            point_map = list(range(board_rows * board_cols))
            complete = True
            used_rows = list(range(1, board_rows + 1))
            used_cols = list(range(1, board_cols + 1))
    if comp_enabled_snapshot:
        warnings.append({"code": "compensation_snapshot_not_applied",
                         "detail": "source snapshot records resistance compensation enabled, but raw frames only carry R16 codes; exported resistance is uncompensated raw LUT decode and the snapshot is reported in metadata"})
    if effective in ("sensor_identity", "board_identity"):
        identity_note = "no mapping snapshot recorded; raw board logical coordinates (sensor == board)"
    else:
        identity_note = ""
    coordinate_note = ""
    if effective == "sensor":
        coordinate_note = (f"sensor-coordinate output {sensor_rows}x{sensor_cols} ({sensor_rows * sensor_cols} points) mapped once from raw board {board_rows}x{board_cols}; "
                           "R/C are 1-based sensor logical indices; raw codes/quality move with the same index; unused board channels are excluded and are not bad points")
    elif effective == "board_diagnostic":
        coordinate_note = (f"board diagnostic output {board_rows}x{board_cols} ({board_rows * board_cols} points) in raw board logical coordinates; "
                           "includes unmapped channels as raw readings; unused channels are not sensor bad points; mapping snapshot recorded in metadata")
    else:
        coordinate_note = f"raw board logical coordinates {board_rows}x{board_cols} ({board_rows * board_cols} points); no mapping snapshot recorded"
    unused_vs_bad = {
        "mapped_sensor_points": int(sensor_rows * sensor_cols) if (present and norm is not None and norm.get("complete")) else None,
        "board_points": int(board_rows * board_cols),
        "unused_channels_excluded_from_sensor_output": bool(effective == "sensor"),
        "unused_board_rows_1based": unused_rows, "unused_board_cols_1based": unused_cols,
        "undetermined_board_rows_1based": undet_rows, "undetermined_board_cols_1based": undet_cols,
        "unused_vs_bad": "unused board rows/cols have no physical sensor connection and are excluded from sensor-coordinate output; they are never marked as bad points. Mapped sensor points with invalid/reserved/saturated/over-range R16 codes stay at their coordinates with ohm blank and a quality enum.",
    }
    sensor_context_meta = {
        "schema": SENSOR_CONTEXT_SCHEMA,
        "sensor": sensor_meta, "profile": profile_meta, "curve": curve_meta, "wiring": wiring_meta,
        "path": path_meta, "compensation": comp, "rate": rate, "unused_vs_bad": unused_vs_bad,
        "resistance_compensation_applied": False,
        "identity_note": identity_note,
    }
    mapping_meta = _build_mapping_meta(board_rows, board_cols, sensor_rows, sensor_cols, output_rows, output_cols, norm,
                                       present=present, injected=injected_flag, mapping_source=mapping_source,
                                       coordinate_space=effective, diagnostic=diagnostic, identity=identity,
                                       valid=valid, reason=reason, ctx=ctx, source=source)
    return MappingResolution(
        board_rows=board_rows, board_cols=board_cols, sensor_rows=sensor_rows, sensor_cols=sensor_cols,
        output_rows=output_rows, output_cols=output_cols, axis_swap=bool((norm or {}).get("axis_swap", False)),
        complete=bool(complete), point_map=point_map, coordinate_space=effective,
        diagnostic=bool(diagnostic), identity=bool(identity), applied=bool(applied),
        used_board_rows=used_rows, used_board_cols=used_cols,
        unused_board_rows=unused_rows, unused_board_cols=unused_cols,
        undetermined_board_rows=undet_rows, undetermined_board_cols=undet_cols,
        undetermined_sensor_rows=undet_sr, undetermined_sensor_cols=undet_sc,
        sensor_row_to_board=list((norm or {}).get("sensor_row_to_board") or []) if norm else None,
        sensor_col_to_board=list((norm or {}).get("sensor_col_to_board") or []) if norm else None,
        mapping_meta=mapping_meta, sensor_context_meta=sensor_context_meta,
        coordinate_note=coordinate_note, unused_vs_bad=unused_vs_bad, rate=rate,
        compensation=comp, curve=curve_meta, sensor=sensor_meta, profile=profile_meta,
        wiring=wiring_meta, path=path_meta, warnings=warnings,
    )


def _norm_board_list_raw(value):
    "ZH: 宽松读取未校验映射中的通道清单用于板端诊断元数据。 EN: Lenient channel-list reader for board-diagnostic metadata of unvalidated mappings."
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        v = _int_or_none(item)
        if v is not None:
            out.append(v)
    return out


# ---------------------------------------------------------------------------
# Plan | ZH: 导出计划
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Plan | ZH: 导出计划
# ---------------------------------------------------------------------------
@dataclass
class ExportPlan:
    "ZH: 一次导出的确定计划（来源摘要、解析后的范围/抽取/命中帧、列分组/表、Excel 警告、行数公式）。 EN: Deterministic plan for one export (source summary, resolved range/extraction/hits, column groups/tables, Excel warnings, row-count formula)."

    plan_id: str
    created_utc: str
    source: dict
    selection: dict
    content: str
    layout: str
    measures: tuple
    include_unwrapped: bool
    rows: int
    cols: int
    frame_keys: list
    tables: list
    points: list
    matrix_rows: Optional[list]
    matrix_cols: Optional[list]
    output_frames: int
    range_hit_frames: int
    data_rows: int
    column_count: int
    column_count_total: int
    table_count: int
    units_kind: str
    row_formula: dict
    extraction: dict
    range_resolved: dict
    excel: dict
    warnings: list
    export_ctx: dict
    sampled: bool = False
    coordinate_space: str = "sensor_identity"
    raw_rows: int = 0
    raw_cols: int = 0
    output_rows: int = 0
    output_cols: int = 0
    point_map: list = field(default_factory=list)
    mapping_applied: bool = False
    mapping: dict = field(default_factory=dict)
    sensor_context: dict = field(default_factory=dict)

    def to_dict(self, *, include_columns: bool = True) -> dict:
        d = {
            "plan_id": self.plan_id, "created_utc": self.created_utc, "source": self.source,
            "content": self.content, "layout": self.layout, "measures": list(self.measures),
            "include_unwrapped": bool(self.include_unwrapped),
            "geometry": {"rows": int(self.rows), "cols": int(self.cols)},
            "raw_geometry": {"rows": int(self.raw_rows), "cols": int(self.raw_cols)},
            "output_geometry": {"rows": int(self.output_rows or self.rows), "cols": int(self.output_cols or self.cols)},
            "coordinate_space": self.coordinate_space, "mapping_applied": bool(self.mapping_applied),
            "mapping": self.mapping,
            "frame_keys": list(self.frame_keys),
            "tables": [], "points_count": len(self.points),
            "output_frames": int(self.output_frames), "range_hit_frames": int(self.range_hit_frames),
            "data_rows": int(self.data_rows), "column_count": int(self.column_count),
            "column_count_total": int(self.column_count_total), "table_count": int(self.table_count),
            "units_kind": self.units_kind, "row_formula": self.row_formula,
            "extraction": self.extraction, "range": self.range_resolved,
            "excel": self.excel, "warnings": list(self.warnings), "sampled": bool(self.sampled),
            "selection": self.selection,
        }
        for t in self.tables:
            tt = {k: v for k, v in t.items() if k != "columns"}
            if include_columns:
                tt["columns"] = list(t.get("columns") or [])
            d["tables"].append(tt)
        return d


def _validate_range_geometry(rows: int, cols: int, sel: Selection):
    if sel.rows is not None:
        if len(sel.rows) != 2:
            raise CsvExportError("invalid_range", "rows must be [start, end]")
        r0, r1 = int(sel.rows[0]), int(sel.rows[1])
        if not (0 <= r0 <= r1 < rows):
            raise CsvExportError("point_out_of_range", f"row range {r0}..{r1} outside 0..{rows - 1}")
    if sel.cols is not None:
        if len(sel.cols) != 2:
            raise CsvExportError("invalid_range", "cols must be [start, end]")
        c0, c1 = int(sel.cols[0]), int(sel.cols[1])
        if not (0 <= c0 <= c1 < cols):
            raise CsvExportError("point_out_of_range", f"col range {c0}..{c1} outside 0..{cols - 1}")


def _build_tables(sel: Selection, rows: int, cols: int, points: list, frame_keys: list) -> tuple:
    """ZH: 构建列分组/表：宽表列超限且允许拆分时按测点或列拆表（各表保留相同帧键）；
    长表单表；矩阵按列范围拆表。返回 (tables, matrix_rows, matrix_cols, per_frame_rows, split_info)。
    EN: Build column groups/tables: wide tables over the column limit are split by points or columns (each
    table keeps the same frame keys); long table is single; matrix splits by columns. Returns
    (tables, matrix_rows, matrix_cols, per_frame_rows, split_info)."""
    W = coord_width(rows, cols)
    measures = list(sel.measures)
    tables = []
    matrix_rows = None
    matrix_cols = None
    per_frame_rows = []
    split_info = None
    max_cols = int(sel.max_columns_per_table)
    split_enabled = bool(sel.split_columns)
    if sel.layout == "wide":
        per_point_cols = []
        for r, c in points:
            label = f"R{r + 1:0{W}d}C{c + 1:0{W}d}"
            per_point_cols.append([f"{label}_{WIDE_SUFFIX[m]}" for m in measures])
        total_cols = len(frame_keys) + len(points) * len(measures)
        if split_enabled and total_cols > max_cols:
            per_table = (max_cols - len(frame_keys)) // max(1, len(measures))
            if per_table < 1:
                raise CsvExportError("cannot_split_columns",
                                     "max_columns_per_table is too small for the fixed frame keys plus one point")
            chunks = [points[i:i + per_table] for i in range(0, len(points), per_table)]
            split_info = {"split": True, "split_by": "point", "tables": len(chunks),
                          "points_per_table": int(per_table), "max_columns_per_table": max_cols}
        else:
            chunks = [points]
        start_pi = 0
        for ti, chunk in enumerate(chunks, start=1):
            cols_: list = list(frame_keys)
            for pi in range(start_pi, start_pi + len(chunk)):
                cols_.extend(per_point_cols[pi])
            start_pi += len(chunk)
            tables.append({"table": ti, "kind": "points", "points": [[int(r), int(c)] for r, c in chunk],
                           "column_count": len(cols_), "columns": cols_,
                           "first_column": cols_[len(frame_keys)] if len(cols_) > len(frame_keys) else "",
                           "last_column": cols_[-1],
                           "frame_keys": list(frame_keys)})
            per_frame_rows.append(1)
    elif sel.layout == "long":
        cols_ = list(frame_keys) + ["row1", "col1"] + [LONG_COLUMN[m] for m in measures]
        tables.append({"table": 1, "kind": "all_points", "points": [[int(r), int(c)] for r, c in points],
                       "column_count": len(cols_), "columns": cols_,
                       "first_column": cols_[len(frame_keys)] if len(cols_) > len(frame_keys) else "",
                       "last_column": cols_[-1], "frame_keys": list(frame_keys)})
        per_frame_rows.append(len(points))
    elif sel.layout == "matrix":
        if sel.content == "range":
            matrix_rows = [int(sel.rows[0]), int(sel.rows[1])] if sel.rows is not None else [0, rows - 1]
            matrix_cols = [int(sel.cols[0]), int(sel.cols[1])] if sel.cols is not None else [0, cols - 1]
        else:
            matrix_rows = [0, rows - 1]
            matrix_cols = [0, cols - 1]
        c0, c1 = int(matrix_cols[0]), int(matrix_cols[1])
        selected_cols = list(range(c0, c1 + 1))
        total_cols = len(frame_keys) + 1 + len(selected_cols) * len(measures)
        if split_enabled and total_cols > max_cols:
            per_table = (max_cols - len(frame_keys) - 1) // max(1, len(measures))
            if per_table < 1:
                raise CsvExportError("cannot_split_columns",
                                     "max_columns_per_table is too small for the fixed frame keys plus one column")
            col_chunks = [selected_cols[i:i + per_table] for i in range(0, len(selected_cols), per_table)]
            split_info = {"split": True, "split_by": "column", "tables": len(col_chunks),
                          "cols_per_table": int(per_table), "max_columns_per_table": max_cols}
        else:
            col_chunks = [selected_cols]
        n_rows = int(matrix_rows[1] - matrix_rows[0] + 1)
        for ti, cchunk in enumerate(col_chunks, start=1):
            cols_ = list(frame_keys) + ["row1"]
            for c in cchunk:
                cols_.extend([f"C{c + 1:0{W}d}_{WIDE_SUFFIX[m]}" for m in measures])
            tables.append({"table": ti, "kind": "cols", "cols": [int(c) for c in cchunk],
                           "rows": [int(matrix_rows[0]), int(matrix_rows[1])],
                           "column_count": len(cols_), "columns": cols_,
                           "first_column": f"C{cchunk[0] + 1:0{W}d}_{WIDE_SUFFIX[measures[0]]}" if cchunk else "",
                           "last_column": cols_[-1], "frame_keys": list(frame_keys)})
            per_frame_rows.append(n_rows)
    else:
        raise CsvExportError("invalid_layout", f"unsupported layout {sel.layout!r}")
    return tables, matrix_rows, matrix_cols, per_frame_rows, split_info


def _excel_info(sel: Selection, tables: list, per_frame_rows: list, output_units: int, data_rows: int,
                units_kind: str, max_event_entries: int = 0) -> dict:
    "ZH: Excel 工作表限制（1,048,576 行含表头 / 16,384 列）警告；自动分卷按 1,000,000 数据行切分时每卷安全。 EN: Excel worksheet limits (1,048,576 rows incl. header / 16,384 columns) warning; auto chunking at 1,000,000 data rows keeps each part safe."
    limits = sel.chunks.limits()
    max_cols = max([int(t.get("column_count") or 0) for t in tables] or [0])
    col_warning = max_cols > EXCEL_MAX_COLUMNS
    row_warning = False
    max_rows_per_unit = max(per_frame_rows) if per_frame_rows else 0
    if limits["mode"] == "single":
        row_warning = (data_rows + 1) > EXCEL_MAX_ROWS
    elif limits["mode"] == "custom":
        if limits["frames"] is not None:
            if units_kind == "entries":
                bound = int(limits["frames"]) * max(1, max_event_entries) + 1
            else:
                bound = int(limits["frames"]) * max_rows_per_unit + 1
            row_warning = bound > EXCEL_MAX_ROWS
        else:
            row_warning = (data_rows + 1) > EXCEL_MAX_ROWS
    elif limits["mode"] == "auto":
        if units_kind == "entries":
            row_warning = (DEFAULT_MAX_CHUNK_ROWS + max(1, max_event_entries) + 1) > EXCEL_MAX_ROWS
        else:
            row_warning = (DEFAULT_MAX_CHUNK_ROWS + max_rows_per_unit + 1) > EXCEL_MAX_ROWS
    return {
        "row_limit": EXCEL_MAX_ROWS, "column_limit": EXCEL_MAX_COLUMNS,
        "row_warning": bool(row_warning), "column_warning": bool(col_warning),
        "any_warning": bool(row_warning or col_warning),
        "max_table_columns": int(max_cols), "table_count": len(tables),
        "chunk_mode": limits["mode"],
        "note": "Excel limits apply to one worksheet (header counts as a row). A single CSV for Python/MATLAB may exceed them after explicit confirmation; wide tables over 16,384 columns are split by point/column by default so every table keeps the same frame keys.",
    }


def _row_formula(sel: Selection, output_units: int, range_hit_frames: int, points_count: int,
                 per_frame_rows: list, data_rows: int, units_kind: str) -> dict:
    if units_kind == "entries":
        return {"kind": "temperature_events", "formula": "data_rows = temperature entries in range",
                "data_rows": int(data_rows), "events": int(output_units),
                "note": "temperature is an independent event stream; it is never repeated per pixel"}
    n_tables = len(per_frame_rows)
    if sel.layout == "wide":
        formula = ("wide tables (column split): data_rows = frames x tables; each table has one row per frame and the same frame keys"
                   if n_tables > 1 else "wide (default): data_rows = frames (one row per frame)")
        base = {"kind": "wide", "formula": formula, "frames": int(output_units), "tables": n_tables,
                "rows_per_frame": 1, "data_rows": int(data_rows), "points": int(points_count)}
    elif sel.layout == "long":
        base = {"kind": "long", "formula": "long: data_rows = frames x exported points",
                "frames": int(output_units), "points": int(points_count),
                "rows_per_frame": int(points_count), "data_rows": int(data_rows)}
    else:
        rows_per_frame = per_frame_rows[0] if per_frame_rows else 0
        base = {"kind": "matrix", "formula": "matrix/grid: data_rows = frames x selected rows x tables",
                "frames": int(output_units), "rows_per_frame": int(rows_per_frame),
                "tables": n_tables, "data_rows": int(data_rows)}
    base["range_hit_frames"] = int(range_hit_frames)
    return base


def _public_source_for_plan(source, frames_total: Optional[int], experiment_duration_s: Optional[float]) -> dict:
    info = source.summary()
    info["frames_total"] = (int(frames_total) if frames_total is not None else info.get("manifest_frames"))
    info["experiment_duration_s"] = (round(float(experiment_duration_s), 9) if experiment_duration_s is not None else None)
    info.pop("path", None)
    return info


def _manifest_duration_seconds(manifest: dict) -> Optional[float]:
    def _parse(raw):
        if not raw:
            return None
        try:
            text = str(raw).strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            return datetime.fromisoformat(text).timestamp()
        except Exception:
            return None
    a = _parse((manifest or {}).get("created_utc"))
    b = _parse((manifest or {}).get("ended_utc"))
    if a is not None and b is not None and b >= a:
        return float(b - a)
    return None


def build_plan(source, selection, *, progress_cb: Optional[Callable[[dict], None]] = None) -> ExportPlan:
    """ZH: 流式扫描索引/温度事件并解析范围、抽取、命中帧、列分组、Excel 警告与行数公式；
    不把整份索引载入内存，也不读取帧数据（单帧导出除外）。空选/越界/零帧给出稳定 code。
    EN: Stream-scan index/temperature events and resolve range, extraction, hit frames, column groups,
    Excel warnings and row-count formula without loading the whole index or frames. Empty/out-of-range/zero-frame
    cases raise stable codes."""
    sel = selection if isinstance(selection, Selection) else Selection.from_dict(selection)
    sel = sel.normalized()
    raw_rows, raw_cols = int(source.rows), int(source.cols)
    if raw_rows <= 0 or raw_cols <= 0:
        raise CsvExportError("unsupported_record", "source geometry is invalid")
    if sel.content == "temperature":
        return _build_temperature_plan(source, sel)
    mapping = resolve_export_mapping(source, sel.coordinate_space, injected=sel.mapping)
    rows, cols = int(mapping.output_rows), int(mapping.output_cols)
    mapping_summary = mapping.summary()
    mapping_summary["coordinate_note"] = mapping.coordinate_note
    _validate_range_geometry(rows, cols, sel)
    points = []
    matrix_rows = None
    matrix_cols = None
    if sel.content == "points":
        if not sel.points:
            raise CsvExportError("empty_selection", "no points selected")
        seen = set()
        for item in sel.points:
            try:
                r, c = int(item[0]), int(item[1])
            except (TypeError, ValueError, IndexError):
                raise CsvExportError("invalid_point", f"invalid point {item!r}")
            if not (0 <= r < rows and 0 <= c < cols):
                raise CsvExportError("point_out_of_range", f"point ({r}, {c}) is outside {rows}x{cols}")
            if (r, c) not in seen:
                seen.add((r, c))
                points.append((r, c))
    elif sel.content == "range":
        r0, r1 = (int(sel.rows[0]), int(sel.rows[1])) if sel.rows is not None else (0, rows - 1)
        c0, c1 = (int(sel.cols[0]), int(sel.cols[1])) if sel.cols is not None else (0, cols - 1)
        points = [(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)]
    else:
        points = [(r, c) for r in range(rows) for c in range(cols)]
    frame_keys = list(FRAME_KEYS) + ([UNWRAPPED_KEY] if sel.include_unwrapped else [])
    entries_iter = source.iter_index()
    try:
        first = next(entries_iter)
    except StopIteration:
        raise CsvExportError("empty_source", "source contains no frames")
    base_ns = int(first.recv_mono_ns)
    warnings = list(mapping.warnings)
    export_ctx = {"base_ns": base_ns}
    target_frame = None
    range_resolved = {}
    extraction_dict = sel.extraction.to_dict()
    sampled = sel.extraction.active
    if sel.content == "frame":
        if sel.range.mode != "all":
            raise CsvExportError("invalid_range", "single-frame export uses frame_index; range must be all")
        if isinstance(source, CurrentFrameSource):
            target_frame = int(source.frame_index) if sel.frame_index is None else int(sel.frame_index)
            if target_frame != int(source.frame_index):
                raise CsvExportError("frame_out_of_range",
                                     f"frozen current frame is frame_index {source.frame_index}, not {target_frame}")
        else:
            target_frame = int(sel.frame_index) if sel.frame_index is not None else 0
            if target_frame < 0:
                raise CsvExportError("frame_out_of_range", "frame_index must be >= 0")
        if sel.extraction.active:
            raise CsvExportError("invalid_extraction", "extraction does not apply to a single-frame export")
        selector = _RangeSelector(RangeSpec("all"), base_ns, content="frame", frame_index=target_frame)
        found = None
        seen_count = 0
        for entry in _chain_first(first, entries_iter):
            seen_count += 1
            hit = selector.feed(entry)
            if hit is not None:
                found = hit
                break
            if entry.i > target_frame:
                break
        if found is None:
            raise CsvExportError("frame_out_of_range",
                                 f"frame_index {target_frame} does not exist (frames seen: {seen_count})",
                                 {"frame_index": target_frame, "frames_seen": seen_count})
        entry = found["entry"]
        rel_ns = found["rel_ns"]
        manifest_frames = int((source.manifest.get("counts") or {}).get("frames") or 0)
        frames_total = manifest_frames if manifest_frames > 0 else seen_count
        exp_dur = _manifest_duration_seconds(source.manifest)
        range_resolved = {
            "mode": "frame", "requested": {"mode": "frame", "frame_index": target_frame},
            "first_frame_index": entry.i, "last_frame_index": entry.i,
            "first_seq": entry.seq, "last_seq": entry.seq,
            "first_host_rel_s": rel_ns / 1e9, "last_host_rel_s": rel_ns / 1e9,
            "first_host_utc": format_iso_utc_ns(entry.recv_unix_ns),
            "last_host_utc": format_iso_utc_ns(entry.recv_unix_ns),
            "covered_duration_s": 0.0, "experiment_duration_s": exp_dur,
            "frames_total": frames_total, "frames_total_source": "manifest" if manifest_frames > 0 else "stream",
            "range_hit_frames": 1, "output_frames": 1,
            "seq_gaps": 0, "missing_frames_est": 0, "identical_timestamps": 0,
            "nonuniform_timestamps": False, "target_frame_index": target_frame,
        }
        export_ctx.update({"target_frame_index": target_frame, "unwrap_first_us": found["unwrap_us"]})
        output_frames = 1
        range_hit_frames = 1
        output_units = 1
        units_kind = "frames"
        if source.incomplete:
            warnings.append({"code": "incomplete_source", "detail": "source is marked incomplete/interrupted; only verified index frames are exported"})
    else:
        spec = sel.range
        window_start_ns = None
        if spec.mode == "last":
            pre_count, pre_last_rel = _prepass_frames(source)
            if pre_count == 0:
                raise CsvExportError("empty_source", "source contains no frames")
            window_start_ns = int(pre_last_rel) - int(round(float(spec.seconds) * 1e9))
        selector = _RangeSelector(spec, base_ns, content=sel.content, window_start_ns=window_start_ns,
                                  extraction=sel.extraction)
        for entry in _chain_first(first, entries_iter):
            selector.feed(entry)
        frames_total = selector.total_seen
        if frames_total == 0:
            raise CsvExportError("empty_source", "source contains no frames")
        if sel.range.mode == "frames":
            if sel.range.start_frame >= frames_total:
                raise CsvExportError("frame_out_of_range",
                                     f"start_frame {sel.range.start_frame} is beyond the last frame {frames_total - 1}",
                                     {"frames_total": frames_total, "start_frame": sel.range.start_frame})
            if sel.range.end_frame > frames_total - 1:
                warnings.append({"code": "frame_range_clamped",
                                 "detail": f"end_frame {sel.range.end_frame} clamped to {frames_total - 1}",
                                 "requested_end": sel.range.end_frame, "clamped_end": frames_total - 1})
        if selector.range_hits == 0 or selector.output_hits == 0:
            raise CsvExportError("empty_selection",
                                 "the selected range contains no frames" if selector.range_hits == 0 else "extraction selected no frames",
                                 {"mode": sel.range.mode, "range_hit_frames": selector.range_hits,
                                  "output_frames": selector.output_hits, "frames_total": frames_total})
        first_out, last_out = selector.output_first, selector.output_last
        first_out_rel = int(first_out.recv_mono_ns) - base_ns
        last_out_rel = int(last_out.recv_mono_ns) - base_ns
        exp_dur = (selector.last_rel_ns / 1e9) if selector.last_rel_ns is not None else None
        range_resolved = {
            "mode": spec.mode, "requested": spec.to_dict(),
            "first_frame_index": first_out.i, "last_frame_index": last_out.i,
            "first_seq": first_out.seq, "last_seq": last_out.seq,
            "first_host_rel_s": first_out_rel / 1e9, "last_host_rel_s": last_out_rel / 1e9,
            "first_host_utc": format_iso_utc_ns(first_out.recv_unix_ns),
            "last_host_utc": format_iso_utc_ns(last_out.recv_unix_ns),
            "covered_duration_s": (last_out_rel - first_out_rel) / 1e9,
            "experiment_duration_s": exp_dur,
            "frames_total": frames_total, "frames_total_source": "stream",
            "range_hit_frames": int(selector.range_hits), "output_frames": int(selector.output_hits),
            "range_first_frame_index": selector.range_first.i if selector.range_first is not None else None,
            "range_last_frame_index": selector.range_last.i if selector.range_last is not None else None,
            "seq_gaps": int(selector.seq_gaps), "missing_frames_est": int(selector.missing_frames),
            "identical_timestamps": int(selector.identical_timestamps),
            "nonuniform_timestamps": bool(selector.nonuniform),
        }
        if spec.mode == "frames":
            range_resolved["resolved_start_frame"] = int(spec.start_frame)
            range_resolved["resolved_end_frame"] = int(min(spec.end_frame, frames_total - 1))
        export_ctx.update({"window_start_ns": window_start_ns, "extract_t0_ns": selector.extract_t0_ns})
        output_frames = int(selector.output_hits)
        range_hit_frames = int(selector.range_hits)
        output_units = output_frames
        units_kind = "frames"
        if selector.seq_gaps:
            warnings.append({"code": "seq_gaps", "detail": f"{selector.seq_gaps} seq gap(s), estimated missing frames {selector.missing_frames}; gaps are never filled",
                             "seq_gaps": int(selector.seq_gaps), "missing_frames_est": int(selector.missing_frames)})
        if selector.identical_timestamps:
            warnings.append({"code": "identical_timestamps", "detail": f"{selector.identical_timestamps} frame(s) share the previous frame receive timestamp; kept in original order, never sorted by device counter",
                             "count": int(selector.identical_timestamps)})
        if selector.nonuniform:
            warnings.append({"code": "nonuniform_timestamps", "detail": "receive timestamps are non-uniform; ranges are evaluated on actual receive timestamps, never duration x configured rate"})
        if source.incomplete:
            warnings.append({"code": "incomplete_source", "detail": "source is marked incomplete/interrupted; only verified index frames are exported"})
    if sampled:
        warnings.append({"code": "sampled_not_averaged", "detail": f"extraction mode {sel.extraction.mode}: sampled, not averaged; intervals created by extraction are not dropped frames"})
    tables, matrix_rows, matrix_cols, per_frame_rows, split_info = _build_tables(sel, rows, cols, points, frame_keys)
    if split_info and split_info.get("split"):
        warnings.append({"code": "wide_columns_split",
                         "detail": f"{len(tables)} tables split by {split_info['split_by']} to stay within {split_info['max_columns_per_table']} columns; all tables keep the same frame keys",
                         "tables": len(tables), "split_by": split_info["split_by"]})
    data_rows = int(output_frames * sum(per_frame_rows))
    excel = _excel_info(sel, tables, per_frame_rows, output_units, data_rows, units_kind)
    if excel["row_warning"]:
        warnings.append({"code": "excel_row_limit", "detail": "a single CSV sheet would exceed Excel's row limit; confirm before exporting for Excel or switch to auto/row-bounded chunking", "limit": EXCEL_MAX_ROWS})
    if excel["column_warning"]:
        warnings.append({"code": "excel_column_limit", "detail": "a table exceeds Excel's column limit; enable column splitting or reduce points/measures", "limit": EXCEL_MAX_COLUMNS})
    row_formula = _row_formula(sel, output_units, range_hit_frames, len(points), per_frame_rows, data_rows, units_kind)
    column_count = max([int(t["column_count"]) for t in tables] or [0])
    column_count_total = sum(int(t["column_count"]) for t in tables)
    plan = ExportPlan(
        plan_id=uuid.uuid4().hex[:16], created_utc=_now_iso(),
        source=_public_source_for_plan(source, range_resolved.get("frames_total"), range_resolved.get("experiment_duration_s")),
        selection=sel.to_dict(), content=sel.content, layout=sel.layout, measures=tuple(sel.measures),
        include_unwrapped=bool(sel.include_unwrapped), rows=rows, cols=cols, frame_keys=frame_keys,
        tables=tables, points=[[int(r), int(c)] for r, c in points],
        matrix_rows=matrix_rows, matrix_cols=matrix_cols,
        output_frames=int(output_units), range_hit_frames=int(range_hit_frames), data_rows=int(data_rows),
        column_count=int(column_count), column_count_total=int(column_count_total), table_count=len(tables),
        units_kind=units_kind, row_formula=row_formula, extraction=extraction_dict,
        range_resolved=range_resolved, excel=excel, warnings=warnings, export_ctx=export_ctx, sampled=bool(sampled),
        coordinate_space=mapping.coordinate_space, raw_rows=raw_rows, raw_cols=raw_cols,
        output_rows=rows, output_cols=cols, point_map=list(mapping.point_map),
        mapping_applied=bool(mapping.applied), mapping=mapping_summary, sensor_context=mapping.sensor_context_meta,
    )
    if progress_cb is not None:
        try:
            progress_cb({"phase": "planned", "frames_total": output_units, "data_rows_total": data_rows})
        except Exception:
            pass
    return plan


def _build_temperature_plan(source, sel: Selection) -> ExportPlan:
    "ZH: 温度事件流计划：范围只支持 all/time/last/duration；无温度数据抛 no_temperature_data；范围内无事件抛 empty_selection。 EN: Temperature event plan: time-based ranges only; no temperature data raises no_temperature_data; empty range raises empty_selection."
    if sel.layout not in ("events", "wide", "long"):
        raise CsvExportError("invalid_layout", "temperature export supports only the event stream layout")
    if sel.range.mode not in ("all", "time", "last", "duration"):
        raise CsvExportError("invalid_range", "temperature events support all/time/last/duration ranges, not frame ranges")
    if sel.extraction.active:
        raise CsvExportError("invalid_extraction", "extraction does not apply to the temperature event stream")
    mapping = resolve_export_mapping(source, "board", injected=sel.mapping)
    mapping_summary = mapping.summary()
    mapping_summary["coordinate_note"] = mapping.coordinate_note
    first = None
    for entry in source.iter_index():
        first = entry
        break
    if first is None:
        raise CsvExportError("empty_source", "source contains no frames")
    base_ns = int(first.recv_mono_ns)
    frames_total, last_frame_rel = _prepass_frames(source)
    window_start_ns = None
    if sel.range.mode == "last":
        window_start_ns = int(last_frame_rel) - int(round(float(sel.range.seconds) * 1e9))
    total_entries_all = 0
    total_events_all = 0
    hit_entries = 0
    hit_events = 0
    max_event_entries = 0
    first_rel = None
    last_rel = None
    first_utc = None
    last_utc = None
    for ev in source.iter_temps():
        total_events_all += 1
        entries = ev.get("entries") or []
        n_entries = len(entries) if isinstance(entries, list) else 0
        total_entries_all += n_entries
        recv = ev.get("recv_mono_ns")
        try:
            rel_ns = (int(recv) - base_ns) if recv is not None else 0
        except (TypeError, ValueError):
            rel_ns = 0
        if not _temp_in_range(sel.range, rel_ns, window_start_ns):
            continue
        hit_events += 1
        hit_entries += n_entries
        max_event_entries = max(max_event_entries, n_entries)
        if first_rel is None:
            first_rel = rel_ns
            first_utc = format_iso_utc_ns(int(ev.get("recv_unix_ns") or 0))
        last_rel = rel_ns
        last_utc = format_iso_utc_ns(int(ev.get("recv_unix_ns") or 0))
    if total_events_all == 0 or total_entries_all == 0:
        raise CsvExportError("no_temperature_data", "the source contains no temperature events/entries; temperature export is unavailable",
                             {"events": total_events_all, "entries": total_entries_all})
    if hit_entries == 0:
        raise CsvExportError("empty_selection", "no temperature entries fall inside the selected range",
                             {"range": sel.range.to_dict(), "total_entries": total_entries_all})
    output_units = hit_events
    data_rows = hit_entries
    tables = [{"table": 1, "kind": "events", "columns": list(TEMP_COLUMNS), "column_count": len(TEMP_COLUMNS),
               "first_column": TEMP_COLUMNS[0], "last_column": TEMP_COLUMNS[-1], "frame_keys": []}]
    per_frame_rows = [1]
    excel = _excel_info(sel, tables, per_frame_rows, output_units, data_rows, "entries", max_event_entries=max_event_entries)
    warnings = [{"code": "temperature_event_stream", "detail": "temperature is exported as an independent event stream (source/status/time/age), never repeated per pixel; host_rel_s is relative to the original first frame"}]
    if excel["row_warning"]:
        warnings.append({"code": "excel_row_limit", "detail": "a single CSV sheet would exceed Excel's row limit including header", "limit": EXCEL_MAX_ROWS})
    if source.incomplete:
        warnings.append({"code": "incomplete_source", "detail": "source is marked incomplete/interrupted; only verified index frames are exported"})
    covered = ((last_rel - first_rel) / 1e9) if (first_rel is not None and last_rel is not None) else 0.0
    range_resolved = {
        "mode": sel.range.mode, "requested": sel.range.to_dict(),
        "first_frame_index": None, "last_frame_index": None, "first_seq": None, "last_seq": None,
        "first_host_rel_s": (first_rel / 1e9) if first_rel is not None else None,
        "last_host_rel_s": (last_rel / 1e9) if last_rel is not None else None,
        "first_host_utc": first_utc, "last_host_utc": last_utc,
        "covered_duration_s": covered,
        "experiment_duration_s": last_frame_rel / 1e9 if last_frame_rel is not None else None,
        "frames_total": int(frames_total), "frames_total_source": "stream",
        "range_hit_frames": int(hit_events), "output_frames": int(hit_events),
        "hit_entries": int(hit_entries), "hit_events": int(hit_events),
        "seq_gaps": 0, "missing_frames_est": 0, "identical_timestamps": 0, "nonuniform_timestamps": False,
    }
    extraction_dict = {"mode": "none", "every_n": 1, "dt_s": None, "sampled": False,
                       "label": "temperature event stream (no frame extraction)",
                       "note": "extraction does not apply to independent temperature events"}
    row_formula = _row_formula(sel, output_units, hit_events, 0, [1], data_rows, "entries")
    export_ctx = {"base_ns": base_ns, "window_start_ns": window_start_ns}
    plan = ExportPlan(
        plan_id=uuid.uuid4().hex[:16], created_utc=_now_iso(),
        source=_public_source_for_plan(source, frames_total, range_resolved["experiment_duration_s"]),
        selection=sel.to_dict(), content="temperature", layout="events", measures=tuple(sel.measures),
        include_unwrapped=False, rows=int(source.rows), cols=int(source.cols), frame_keys=[],
        tables=tables, points=[], matrix_rows=None, matrix_cols=None,
        output_frames=int(output_units), range_hit_frames=int(hit_events), data_rows=int(data_rows),
        column_count=len(TEMP_COLUMNS), column_count_total=len(TEMP_COLUMNS), table_count=1,
        units_kind="entries", row_formula=row_formula, extraction=extraction_dict,
        range_resolved=range_resolved, excel=excel, warnings=warnings, export_ctx=export_ctx, sampled=False,
        coordinate_space="temperature_event_stream", raw_rows=int(source.rows), raw_cols=int(source.cols),
        output_rows=int(source.rows), output_cols=int(source.cols), point_map=list(range(int(source.rows) * int(source.cols))),
        mapping_applied=False, mapping=mapping_summary, sensor_context=mapping.sensor_context_meta,
    )
    return plan

# ---------------------------------------------------------------------------
# Row encoding | ZH: 行编码
# ---------------------------------------------------------------------------
@dataclass
class EncodedFrame:
    rows: list
    byte_len: int
    data_rows: int


class RowBuilder:
    """ZH: 使用固定 LUT（Ω/质量/码文本）+ 录制时标定压力 LUT 将每帧编码为 CSV 行（不含 CRLF）。
    宽表每帧一行；长表每帧×测点；矩阵每帧×选中行；温度事件逐条。
    EN: Encodes each frame into CSV rows (no CRLF) using fixed LUTs (ohm/quality/code text) plus the
    recording-time calibration pressure LUT. Wide = one row per frame; long = frame x point; matrix =
    frame x selected rows; temperature = event entries."""

    def __init__(self, plan: ExportPlan, source):
        self.plan = plan
        self.source = source
        self.rows_n = int(plan.rows)
        self.cols_n = int(plan.cols)
        self.raw_rows = int(plan.raw_rows or getattr(source, "rows", self.rows_n))
        self.raw_cols = int(plan.raw_cols or getattr(source, "cols", self.cols_n))
        self.point_map = list(plan.point_map or [])
        self.mapping_applied = bool(plan.mapping_applied)
        self.W = coord_width(self.rows_n, self.cols_n)
        self.measures = list(plan.measures)
        self.layout = plan.layout
        self.content = plan.content
        self.include_unwrapped = bool(plan.include_unwrapped)
        self.base_ns = int(plan.export_ctx.get("base_ns", 0))
        self.tables = plan.tables
        self.ohm_text, self.quality_text, self.code_text = _ensure_luts()
        self.pressure = PressureModel(getattr(source, "calibration", None))
        self.pressure_text = self.pressure.text
        self.header_texts = [",".join(t["columns"]) for t in self.tables]
        self.header_bytes = [3 + len(self.header_texts[i].encode("utf-8")) + 2 for i in range(len(self.tables))]
        self._row_labels = [f"R{r + 1:0{self.W}d}" for r in range(self.rows_n)]
        if self.layout == "long":
            self._long_points = [(int(r), int(c), int(r) * self.cols_n + int(c), str(int(r) + 1), str(int(c) + 1)) for r, c in plan.points]
        elif self.layout == "matrix":
            self._matrix_rows = list(range(int(plan.matrix_rows[0]), int(plan.matrix_rows[1]) + 1))
            self._matrix_tables = [[int(c) for c in (t.get("cols") or [])] for t in self.tables]

    def _measure_cells(self, code: int) -> list:
        ohm_text = self.ohm_text
        code_text = self.code_text
        quality_text = self.quality_text
        pressure_text = self.pressure_text
        out = []
        for m in self.measures:
            if m == "ohm":
                out.append(ohm_text[code])
            elif m == "code":
                out.append(code_text[code])
            elif m == "quality":
                out.append(quality_text[code])
            else:
                out.append(pressure_text[code])
        return out

    def frame_cells(self, entry, rel_ns: int, unwrap_us: int) -> list:
        cells = [str(int(entry.i)), str(int(entry.seq)), str(int(entry.us) & 0xFFFFFFFF),
                 format_rel_seconds(rel_ns), format_iso_utc_ns(int(entry.recv_unix_ns))]
        if self.include_unwrapped:
            cells.append(str(int(unwrap_us)))
        return cells

    def encode_frame(self, entry, codes, unwrap_us: int) -> list:
        "ZH: 将一帧编码为各表对应的 EncodedFrame 列表（rows 不含 CRLF；byte_len 含每行 CRLF）。 EN: Encode one frame into one EncodedFrame per table (rows without CRLF; byte_len counts CRLF per row)."
        rel_ns = int(entry.recv_mono_ns) - self.base_ns
        frame_cells = self.frame_cells(entry, rel_ns, unwrap_us)
        prefix = ",".join(frame_cells)
        out = []
        codes_list = codes.tolist() if hasattr(codes, "tolist") else list(codes)
        if self.mapping_applied and self.point_map:
            # ZH: 原始 12×12 码 → 传感器/输出坐标（一次索引搬运，质量与数值不动）。 EN: raw 12x12 codes -> sensor/output coords (moved once by index; values/quality unchanged).
            raw_list = codes_list
            codes_list = [raw_list[i] for i in self.point_map]
        single_ohm = (len(self.measures) == 1 and self.measures[0] == "ohm")
        if self.layout == "wide":
            for t in self.tables:
                cells = list(frame_cells)
                for r, c in t["points"]:
                    code = int(codes_list[int(r) * self.cols_n + int(c)])
                    if single_ohm:
                        cells.append(self.ohm_text[code])
                    else:
                        cells.extend(self._measure_cells(code))
                row = ",".join(cells)
                out.append(EncodedFrame(rows=[row], byte_len=len(row) + 2, data_rows=1))
        elif self.layout == "long":
            rows = []
            base_prefix = prefix + ","
            for r, c, idx, r1, c1 in self._long_points:
                code = int(codes_list[idx])
                if single_ohm:
                    rows.append(base_prefix + r1 + "," + c1 + "," + self.ohm_text[code])
                else:
                    rows.append(base_prefix + r1 + "," + c1 + "," + ",".join(self._measure_cells(code)))
            byte_len = sum(len(x) for x in rows) + 2 * len(rows)
            out.append(EncodedFrame(rows=rows, byte_len=byte_len, data_rows=len(rows)))
        elif self.layout == "matrix":
            for ti, t in enumerate(self.tables):
                rows = []
                cols = self._matrix_tables[ti]
                for r in self._matrix_rows:
                    cells = list(frame_cells)
                    cells.append(self._row_labels[r])
                    row_off = r * self.cols_n
                    for c in cols:
                        code = int(codes_list[row_off + c])
                        if single_ohm:
                            cells.append(self.ohm_text[code])
                        else:
                            cells.extend(self._measure_cells(code))
                    rows.append(",".join(cells))
                byte_len = sum(len(x) for x in rows) + 2 * len(rows)
                out.append(EncodedFrame(rows=rows, byte_len=byte_len, data_rows=len(rows)))
        else:
            raise CsvExportError("invalid_layout", f"unsupported layout {self.layout!r}")
        return out

    def encode_event(self, ev: dict, rel_ns: int) -> EncodedFrame:
        "ZH: 将一条温度事件编码为若干行（列与旧 export_temp_csv 一致，新格式统一 BOM/CRLF）。 EN: Encode one temperature event into rows (same columns as legacy export_temp_csv, in the new BOM/CRLF convention)."
        rows = []
        entries = ev.get("entries") or []
        utc = format_iso_utc_ns(int(ev.get("recv_unix_ns") or 0))
        rel = format_rel_seconds(rel_ns)
        frame_us = ev.get("frame_us", 0)
        boot = ev.get("boot", 0)
        for e in entries:
            st = e.get("status")
            val = e.get("value_centi")
            ok = (st == 0 and val is not None)
            cells = [utc, rel, str(frame_us), str(boot),
                     _safe_cell(e.get("source_id")), _safe_cell(e.get("kind")), _safe_cell(st),
                     (f"{float(val) / 100.0:.2f}" if ok else ""),
                     (str(int(val)) if ok else ""),
                     _safe_cell(e.get("sample_us", 0)), _safe_cell(e.get("age_us", 0))]
            rows.append(",".join(cells))
        byte_len = sum(len(x) for x in rows) + 2 * len(rows)
        return EncodedFrame(rows=rows, byte_len=byte_len, data_rows=len(rows))


# ---------------------------------------------------------------------------
# Target validation | ZH: 目标校验
# ---------------------------------------------------------------------------
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$",
                   "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
                   "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}
_ILLEGAL_NAME = set('<>:"/\\|?*') | {chr(i) for i in range(32)}


def _normalize_export_name(name) -> str:
    text = "" if name is None else str(name).strip()
    if text.lower().endswith(".csv"):
        text = text[:-4].rstrip(" .")
    return text


def _validate_export_name(name: str) -> tuple:
    if not name:
        return False, "invalid_name", "name is empty"
    if name.startswith("."):
        return False, "invalid_name", "name must not start with a dot"
    if any(ch in _ILLEGAL_NAME for ch in name):
        return False, "invalid_name", "name contains characters illegal in file names (< > : \" / \\ | ? * or control)"
    if name.endswith(".") or name.endswith(" "):
        return False, "invalid_name", "name must not end with a dot or space"
    if name.split(".")[0].upper() in _RESERVED_NAMES:
        return False, "invalid_name", "name is reserved by Windows"
    if len(name) > 120:
        return False, "invalid_name", "name is longer than 120 characters"
    if name in (".", ".."):
        return False, "invalid_name", "name must not be . or .."
    return True, "", ""


def validate_target(parent, name, *, source=None, hooks: Optional[ExportHooks] = None) -> dict:
    """ZH: 校验导出位置（父目录存在/非文件/可写、名称合法、不覆盖已有文件/同名目录、不写入源记录目录、路径长度）。
    不创建任何文件或目录；返回 ok/code/message/suggested_name/target_*。
    EN: Validate export location (parent exists/is a directory/writable, name legal, no existing file/same-named
    directory overwritten, target not inside source record directory, path length). Creates nothing; returns
    ok/code/message/suggested_name/target_*."""
    hooks = hooks or ExportHooks()
    base = _normalize_export_name(name)
    parent_text = "" if parent is None else str(parent).strip()
    out = {"ok": False, "code": "", "message": "", "parent": parent_text, "name": base,
           "target_csv": "", "target_meta": "", "target_dir": "", "suggested_name": "",
           "free_bytes": None}
    if not parent_text:
        out.update(code="parent_missing", message="export directory is empty; choose a folder")
        return out
    try:
        parent_path = Path(parent_text)
    except Exception as exc:
        out.update(code="invalid_path", message=f"invalid export directory: {exc}")
        return out
    out["parent"] = str(parent_path)
    out["target_csv"] = str(parent_path / f"{base}.csv") if base else ""
    out["target_meta"] = str(parent_path / f"{base}.metadata.json") if base else ""
    out["target_dir"] = str(parent_path / base) if base else ""
    if not parent_path.exists():
        out.update(code="parent_missing", message="export directory does not exist (removable drive disconnected or folder removed?)")
        return out
    if not parent_path.is_dir():
        out.update(code="parent_not_dir", message="export location is a file, not a directory")
        return out
    ok_name, code, msg = _validate_export_name(base)
    if not ok_name:
        out.update(code=code, message=msg)
        return out
    if len(str(parent_path / f"{base}.metadata.json")) > 250 or len(str(parent_path / base)) > 250:
        out.update(code="path_too_long", message="target path is too long; choose a shorter name or a closer folder")
        return out
    src_dir = getattr(source, "source_dir", None) if source is not None else None
    if src_dir is not None:
        try:
            src_res = Path(src_dir).resolve()
            for cand in (parent_path / f"{base}.csv", parent_path / f"{base}.metadata.json", parent_path / base):
                cand_res = cand.resolve()
                if cand_res == src_res or src_res in cand_res.parents or cand_res in src_res.parents:
                    out.update(code="target_inside_source",
                               message="export target must be outside the source record/draft directory (source data is read-only)")
                    return out
        except OSError:
            pass
    if _target_any_exists(parent_path, base):
        out["suggested_name"] = suggest_available_name(parent_path, base)
        out.update(code="target_exists",
                   message="target already exists (file, metadata or same-named folder); choose another name or accept the suggestion")
        return out
    writable = True
    if hooks.writable is not None:
        try:
            writable = bool(hooks.writable(parent_path))
        except Exception:
            writable = False
    else:
        try:
            writable = bool(os.access(parent_path, os.W_OK))
        except Exception:
            writable = True
    if not writable:
        out.update(code="parent_not_writable", message="export directory is not writable; choose another folder")
        return out
    out.update(ok=True, code="", message="")
    return out


# ---------------------------------------------------------------------------
# Estimation & preview | ZH: 体积估算与预览
# ---------------------------------------------------------------------------
def _sample_positions(total: int, samples: int = 5) -> list:
    "ZH: 首/中/末及均匀位置的确定性样本位置。 EN: Deterministic sample positions across first/mid/last and evenly spaced frames."
    total = int(total)
    if total <= 0:
        return []
    if total == 1:
        return [0]
    k = max(2, min(int(samples or 5), total))
    return sorted({(i * (total - 1)) // (k - 1) for i in range(k)})


def _chunks_for_table(n_units: int, avg_frame_bytes: float, avg_rows_per_unit: float, header_bytes: int,
                      limits: dict, avg_dt_s: float) -> int:
    "ZH: 估算单表卷数（按均值模拟分卷边界）。 EN: Estimate chunk count for one table by simulating boundaries from average sizes."
    if n_units <= 0:
        return 0
    if limits["mode"] == "single":
        return 1
    frames_per_chunk = int(n_units)
    if limits["bytes"] is not None:
        usable = max(1.0, float(limits["bytes"]) - float(header_bytes))
        by_bytes = max(1, int(usable // max(1.0, avg_frame_bytes)))
        frames_per_chunk = min(frames_per_chunk, by_bytes)
    if limits["data_rows"] is not None:
        by_rows = max(1, int(float(limits["data_rows"]) // max(1.0, avg_rows_per_unit)))
        frames_per_chunk = min(frames_per_chunk, by_rows)
    if limits["frames"] is not None:
        frames_per_chunk = min(frames_per_chunk, int(limits["frames"]))
    if limits["seconds"] is not None and avg_dt_s and avg_dt_s > 0:
        by_time = max(1, int(float(limits["seconds"]) / float(avg_dt_s)))
        frames_per_chunk = min(frames_per_chunk, by_time)
    frames_per_chunk = max(1, frames_per_chunk)
    return int(math.ceil(float(n_units) / float(frames_per_chunk)))


def estimate_export(source, plan: ExportPlan, target_dir=None, *, hooks: Optional[ExportHooks] = None,
                    samples: int = 5) -> dict:
    """ZH: 按首中末及均匀位置抽样序列化帧，外推总体积与卷数，加表头/元数据开销与 10% 余量；
    永远标记 estimate_only=True，实际字节以导出结果 actual 为准。
    EN: Sample first/mid/last and evenly spaced frames, extrapolate total bytes and chunk count, add header/
    metadata overhead and a 10% margin. Always labelled estimate_only=True; actual bytes come from the export result."""
    hooks = hooks or ExportHooks()
    sel = Selection.from_dict(plan.selection).normalized()
    limits = sel.chunks.limits()
    builder = RowBuilder(plan, source)
    n_units = int(plan.output_frames)
    n_tables = len(plan.tables)
    per_table_sum = [0.0] * n_tables
    per_table_rows = [0.0] * n_tables
    per_table_min = [None] * n_tables
    per_table_max = [None] * n_tables
    sample_count = 0
    if plan.content == "temperature":
        total_bytes = 0
        total_rows = 0
        events = 0
        for hit in _iter_selected_events(source, plan):
            enc = builder.encode_event(hit["event"], hit["rel_ns"])
            total_bytes += enc.byte_len
            total_rows += enc.data_rows
            events += 1
        sample_count = events
        per_table_sum[0] = float(total_bytes)
        per_table_rows[0] = float(total_rows)
        per_table_min[0] = per_table_max[0] = float(total_bytes)
        avg_dt_s = 0.0
        effective_units = max(1, events)
    else:
        positions = _sample_positions(n_units, samples)
        pos_set = set(positions)
        avg_dt_s = 0.0
        if n_units > 1:
            cov = float(plan.range_resolved.get("covered_duration_s") or 0.0)
            if cov > 0:
                avg_dt_s = cov / float(n_units - 1)
        last_pos = max(positions) if positions else 0
        for idx, hit in enumerate(_iter_selected(source, plan)):
            if idx in pos_set:
                codes = source.read_codes(hit["entry"])
                encs = builder.encode_frame(hit["entry"], codes, hit["unwrap_us"])
                sample_count += 1
                for ti, enc in enumerate(encs):
                    per_table_sum[ti] += float(enc.byte_len)
                    per_table_rows[ti] += float(enc.data_rows)
                    per_table_min[ti] = enc.byte_len if per_table_min[ti] is None else min(per_table_min[ti], enc.byte_len)
                    per_table_max[ti] = enc.byte_len if per_table_max[ti] is None else max(per_table_max[ti], enc.byte_len)
            if idx >= last_pos:
                break
        if sample_count == 0:
            raise CsvExportError("empty_selection", "no frames available for estimation")
        effective_units = n_units
    avg_bytes = [(per_table_sum[i] / max(1, sample_count)) for i in range(n_tables)]
    avg_rows = [(per_table_rows[i] / max(1, sample_count)) for i in range(n_tables)]
    header_bytes = [builder.header_bytes[i] for i in range(n_tables)]
    est_chunks_per_table = []
    est_data_bytes = 0.0
    est_header_bytes = 0.0
    est_bytes_low = 0.0
    est_bytes_high = 0.0
    for ti in range(n_tables):
        n = effective_units
        if plan.content == "temperature":
            avg_event_bytes = avg_bytes[ti] / max(1, sample_count) if sample_count else 0.0
            avg_event_rows = avg_rows[ti] / max(1, sample_count) if sample_count else 0.0
            chunks_i = _chunks_for_table(n, avg_event_bytes, max(1.0, avg_event_rows), header_bytes[ti], limits, 0.0)
            data_i = avg_bytes[ti]
            low_i = data_i
            high_i = data_i
        else:
            chunks_i = _chunks_for_table(n, avg_bytes[ti], max(1.0, avg_rows[ti]), header_bytes[ti], limits, avg_dt_s)
            data_i = avg_bytes[ti] * n
            low_i = (per_table_min[ti] or avg_bytes[ti]) * n
            high_i = (per_table_max[ti] or avg_bytes[ti]) * n
        est_chunks_per_table.append(chunks_i)
        est_data_bytes += data_i
        est_header_bytes += chunks_i * header_bytes[ti]
        est_bytes_low += low_i + chunks_i * header_bytes[ti]
        est_bytes_high += high_i + chunks_i * header_bytes[ti]
    if plan.content == "temperature" and n_tables == 1:
        avg_event_bytes = per_table_sum[0] / max(1, sample_count)
        avg_event_rows = per_table_rows[0] / max(1, sample_count)
        chunks_i = _chunks_for_table(effective_units, avg_event_bytes, max(1.0, avg_event_rows), header_bytes[0], limits, 0.0)
        est_chunks_per_table = [chunks_i]
        est_data_bytes = per_table_sum[0]
        est_header_bytes = chunks_i * header_bytes[0]
        est_bytes_low = per_table_sum[0] + est_header_bytes
        est_bytes_high = est_bytes_low
        avg_bytes = [avg_event_bytes]
        avg_rows = [avg_event_rows]
    est_chunks = sum(est_chunks_per_table)
    metadata_required = bool(sel.metadata) or est_chunks > 1 or n_tables > 1
    columns_chars = sum(len(c) + 1 for t in plan.tables for c in t["columns"])
    points_chars = sum(len(t.get("points") or []) for t in plan.tables)
    if plan.content == "points":
        points_chars += len(plan.points)
    est_meta_bytes = (2400 + est_chunks * 320 + int(columns_chars * 4.2) + int(points_chars * 9) + 1200) if metadata_required else 0
    est_total = int(math.ceil(est_data_bytes + est_header_bytes + est_meta_bytes))
    low_total = int(math.ceil(est_bytes_low + est_meta_bytes * 0.7))
    high_total = int(math.ceil(est_bytes_high + est_meta_bytes * 1.4))
    margin = SPACE_MARGIN_RATIO
    required = int(math.ceil(est_total * (1.0 + margin)))
    free = None
    if target_dir is not None:
        try:
            tp = Path(target_dir)
            if tp.is_dir():
                free = _hook_free_bytes(hooks, tp)
        except Exception:
            free = None
    sufficient = True if free is None else bool(free >= required)
    return {
        "estimate_only": True,
        "method": "sampled_first_mid_last",
        "samples": int(sample_count),
        "estimated_frames": int(effective_units),
        "estimated_data_rows": int(plan.data_rows),
        "estimated_columns": int(plan.column_count),
        "estimated_chunks": int(est_chunks),
        "estimated_tables": int(n_tables),
        "estimated_data_bytes": int(math.ceil(est_data_bytes)),
        "estimated_header_bytes": int(math.ceil(est_header_bytes)),
        "estimated_metadata_bytes": int(est_meta_bytes),
        "estimated_bytes": int(est_total),
        "estimated_bytes_low": int(low_total),
        "estimated_bytes_high": int(high_total),
        "avg_frame_bytes": [round(float(x), 3) for x in avg_bytes],
        "avg_rows_per_frame": [round(float(x), 3) for x in avg_rows],
        "chunks_per_table": est_chunks_per_table,
        "coordinate_space": plan.coordinate_space,
        "raw_geometry": {"rows": int(plan.raw_rows or getattr(source, "rows", 0)), "cols": int(plan.raw_cols or getattr(source, "cols", 0))},
        "output_geometry": {"rows": int(plan.output_rows or plan.rows), "cols": int(plan.output_cols or plan.cols)},
        "raw_frame": {"rows": int(plan.raw_rows or getattr(source, "rows", 0)), "cols": int(plan.raw_cols or getattr(source, "cols", 0)),
                      "wire_bytes": 16 + 2 * int(plan.raw_rows or getattr(source, "rows", 0)) * int(plan.raw_cols or getattr(source, "cols", 0)) + 2,
                      "note": "raw recorded frames remain at board size; small-sensor output does not reduce scan/transfer rate"},
        "margin_ratio": margin,
        "required_bytes": required,
        "peak_temp_bytes": int(est_total),
        "free_bytes": free,
        "sufficient": sufficient,
        "note": "estimate-only: sampled serialization extrapolated to all output units plus headers/metadata; actual bytes and rows are reported by the export result. Chunking does not reduce total size.",
    }


def build_preview(source, plan: ExportPlan, *, max_rows: int = 6) -> list:
    "ZH: 读取首个命中单元并返回预览（表头 + 前 max_rows 行，单元格列表）；只读一帧。 EN: Read the first selected unit and return a preview (header + first max_rows rows as cell lists); reads one frame only."
    builder = RowBuilder(plan, source)
    header = list(plan.tables[0]["columns"]) if plan.tables else []
    rows_out = [header]
    if plan.content == "temperature":
        for hit in _iter_selected_events(source, plan):
            enc = builder.encode_event(hit["event"], hit["rel_ns"])
            for row in enc.rows:
                rows_out.append(row.split(","))
                if len(rows_out) > max_rows:
                    return rows_out
        return rows_out
    for hit in _iter_selected(source, plan):
        codes = source.read_codes(hit["entry"])
        encs = builder.encode_frame(hit["entry"], codes, hit["unwrap_us"])
        for row in encs[0].rows:
            rows_out.append(row.split(","))
            if len(rows_out) > max_rows:
                return rows_out
        break
    return rows_out

# ---------------------------------------------------------------------------
# Results & job | ZH: 结果与后台任务
# ---------------------------------------------------------------------------
@dataclass
class ExportResult:
    "ZH: 导出结果（成功仅在原子提交并核对后为 True）。 EN: Export result (ok is True only after atomic commit and verification)."

    ok: bool = False
    code: str = "failed"
    status: str = "failed"
    message: str = ""
    dry_run: bool = False
    cancelled: bool = False
    target_dir: str = ""
    name: str = ""
    mode: str = ""
    csv_files: list = field(default_factory=list)
    csv_paths: list = field(default_factory=list)
    metadata_path: str = ""
    manifest_path: str = ""
    chunks: list = field(default_factory=list)
    frames_exported: int = 0
    data_rows: int = 0
    files_count: int = 0
    bytes_written: int = 0
    total_bytes: int = 0
    elapsed_s: float = 0.0
    experiment_duration_s: Optional[float] = None
    estimated_bytes: Optional[int] = None
    estimate_only: bool = True
    actual: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    details: dict = field(default_factory=dict)
    plan_digest: dict = field(default_factory=dict)
    exported_utc: str = ""

    def to_dict(self) -> dict:
        return {
            "ok": bool(self.ok), "code": self.code, "status": self.status, "message": self.message,
            "dry_run": bool(self.dry_run), "cancelled": bool(self.cancelled),
            "target_dir": self.target_dir, "name": self.name, "mode": self.mode,
            "csv_files": list(self.csv_files), "csv_paths": list(self.csv_paths),
            "metadata_path": self.metadata_path, "manifest_path": self.manifest_path,
            "chunks": list(self.chunks), "frames_exported": int(self.frames_exported),
            "data_rows": int(self.data_rows), "files_count": int(self.files_count),
            "bytes_written": int(self.bytes_written), "total_bytes": int(self.total_bytes),
            "elapsed_s": round(float(self.elapsed_s), 4),
            "experiment_duration_s": self.experiment_duration_s,
            "estimated_bytes": self.estimated_bytes, "estimate_only": True,
            "actual": dict(self.actual), "warnings": list(self.warnings), "details": dict(self.details),
            "plan_digest": dict(self.plan_digest), "exported_utc": self.exported_utc,
        }


class _Cancelled(Exception):
    pass


def _plan_digest(plan: ExportPlan) -> dict:
    return {
        "content": plan.content, "layout": plan.layout, "measures": list(plan.measures),
        "output_frames": int(plan.output_frames), "data_rows": int(plan.data_rows),
        "column_count": int(plan.column_count), "table_count": int(plan.table_count),
        "first_frame_index": plan.range_resolved.get("first_frame_index"),
        "last_frame_index": plan.range_resolved.get("last_frame_index"),
        "coordinate_space": plan.coordinate_space, "raw_geometry": [int(plan.raw_rows), int(plan.raw_cols)],
        "output_geometry": [int(plan.output_rows or plan.rows), int(plan.output_cols or plan.cols)],
        "mapping_applied": bool(plan.mapping_applied),
        "extraction": plan.extraction.get("mode"), "sampled": bool(plan.sampled),
    }


# ---------------------------------------------------------------------------
# Chunk states | ZH: 分卷状态
# ---------------------------------------------------------------------------
def _should_rotate(limits: dict, header_bytes: int, current: Optional[dict], frame_bytes: int,
                   frame_rows: int, rel_ns: int) -> bool:
    if current is None or current["frames"] == 0:
        return False
    if limits["bytes"] is not None and current["bytes"] + frame_bytes > limits["bytes"]:
        return True
    if limits["data_rows"] is not None and current["data_rows"] + frame_rows > limits["data_rows"]:
        return True
    if limits["frames"] is not None and current["frames"] + 1 > limits["frames"]:
        return True
    if limits["seconds"] is not None and current["first_rel_ns"] is not None:
        if (rel_ns - current["first_rel_ns"]) >= int(round(float(limits["seconds"]) * 1e9)):
            return True
    return False


class _ChunkState:
    "ZH: 单表的分卷写入器：每卷独立 BOM+表头+CRLF；写本任务临时目录；记录首末帧键/序号/相对时间、字节数与 SHA-256。 EN: Per-table chunk writer: every chunk gets its own BOM+header+CRLF; writes into the task temp dir; records frame key ranges, seq, relative time, bytes and SHA-256."

    def __init__(self, tmp_dir: Path, table_index: int, table_count: int, table: dict, limits: dict, hooks: ExportHooks):
        self.tmp_dir = tmp_dir
        self.table_index = int(table_index)
        self.table_count = int(table_count)
        self.table = table
        self.limits = limits
        self.hooks = hooks
        self.header_text = ",".join(table["columns"])
        self.header_bytes = 3 + len(self.header_text.encode("utf-8")) + 2
        self.part_no = 0
        self.fh = None
        self.hasher = None
        self.file_name = ""
        self.current = None
        self.records = []
        self._new_hasher = False

    def _file_name_for(self, part: int) -> str:
        if self.table_count == 1:
            return f"part_{part:04d}.csv"
        return f"table_{self.table_index:04d}_part_{part:04d}.csv"

    def open_chunk(self):
        self.part_no += 1
        self.file_name = self._file_name_for(self.part_no)
        path = self.tmp_dir / self.file_name
        self.fh = open(path, "xb")
        payload = ("\ufeff" + self.header_text + "\r\n").encode("utf-8")
        self.fh.write(payload)
        self.hasher = hashlib.sha256()
        self.hasher.update(payload)
        self.current = {"bytes": len(payload), "data_rows": 0, "frames": 0,
                        "first_rel_ns": None, "last_rel_ns": None,
                        "first_frame_index": None, "last_frame_index": None,
                        "first_seq": None, "last_seq": None}

    def oversize_warnings(self, enc: EncodedFrame) -> list:
        out = []
        if self.limits["bytes"] is not None and (self.header_bytes + enc.byte_len) > self.limits["bytes"]:
            out.append({"code": "oversized_frame_bytes",
                        "detail": f"one unit ({enc.byte_len} bytes + header) exceeds the per-chunk byte limit {self.limits['bytes']}; it is written alone and never split",
                        "table": self.table_index, "unit_bytes": int(enc.byte_len), "limit": int(self.limits["bytes"])})
        if self.limits["data_rows"] is not None and enc.data_rows > self.limits["data_rows"]:
            out.append({"code": "oversized_frame_rows",
                        "detail": f"one unit ({enc.data_rows} data rows) exceeds the per-chunk data-row limit {self.limits['data_rows']}; it is kept whole on frame boundaries",
                        "table": self.table_index, "unit_rows": int(enc.data_rows), "limit": int(self.limits["data_rows"])})
        return out

    def add(self, enc: EncodedFrame, entry, rel_ns: int):
        if self.fh is None:
            self.open_chunk()
        cur = self.current
        if self.hooks.fail_write is not None:
            self.hooks.fail_write(self.part_no, cur["frames"], cur["bytes"])
        payload = "".join(row + "\r\n" for row in enc.rows).encode("utf-8")
        self.fh.write(payload)
        self.hasher.update(payload)
        cur["bytes"] += len(payload)
        cur["frames"] += 1
        cur["data_rows"] += int(enc.data_rows)
        if cur["first_rel_ns"] is None:
            cur["first_rel_ns"] = int(rel_ns)
        cur["last_rel_ns"] = int(rel_ns)
        if entry is not None:
            if cur["first_frame_index"] is None:
                cur["first_frame_index"] = int(entry.i)
                cur["first_seq"] = int(entry.seq)
            cur["last_frame_index"] = int(entry.i)
            cur["last_seq"] = int(entry.seq)

    def close_chunk(self):
        if self.fh is None:
            return
        cur = self.current
        try:
            self.fh.flush()
            try:
                os.fsync(self.fh.fileno())
            except OSError:
                pass
        finally:
            try:
                self.fh.close()
            except Exception:
                pass
        self.fh = None
        digest = self.hasher.hexdigest() if self.hasher is not None else ""
        self.hasher = None
        self.records.append({
            "part": self.part_no, "file": self.file_name, "table": self.table_index,
            "bytes": int(cur["bytes"]), "data_rows": int(cur["data_rows"]), "frames": int(cur["frames"]),
            "header_rows": 1, "sha256": digest,
            "first_frame_index": cur["first_frame_index"], "last_frame_index": cur["last_frame_index"],
            "first_seq": cur["first_seq"], "last_seq": cur["last_seq"],
            "first_host_rel_s": (cur["first_rel_ns"] / 1e9 if cur["first_rel_ns"] is not None else None),
            "last_host_rel_s": (cur["last_rel_ns"] / 1e9 if cur["last_rel_ns"] is not None else None),
        })
        self.current = None
        self.file_name = ""

    def abort(self):
        if self.fh is not None:
            try:
                self.fh.close()
            except Exception:
                pass
            self.fh = None
        self.current = None


class _CountChunkState:
    "ZH: 计数模式（合成均匀数据）分卷状态：不落盘，按首单元实测行宽计数；用于 500 Hz×1 h 等容量/行数验证。 EN: Counting-mode chunk state (uniform synthetic data): no disk writes, counts using the measured first-unit width; used for 500 Hz x 1 h row/chunk/capacity verification."

    def __init__(self, table_index: int, table_count: int, table: dict, limits: dict):
        self.table_index = int(table_index)
        self.table_count = int(table_count)
        self.header_text = ",".join(table["columns"])
        self.header_bytes = 3 + len(self.header_text.encode("utf-8")) + 2
        self.limits = limits
        self.part_no = 0
        self.current = None
        self.records = []
        self.file_name = ""

    def _file_name_for(self, part: int) -> str:
        if self.table_count == 1:
            return f"part_{part:04d}.csv"
        return f"table_{self.table_index:04d}_part_{part:04d}.csv"

    def open_chunk(self):
        self.part_no += 1
        self.file_name = self._file_name_for(self.part_no)
        self.current = {"bytes": self.header_bytes, "data_rows": 0, "frames": 0,
                        "first_rel_ns": None, "last_rel_ns": None,
                        "first_frame_index": None, "last_frame_index": None,
                        "first_seq": None, "last_seq": None}

    def add(self, enc: EncodedFrame, entry, rel_ns: int):
        if self.current is None:
            self.open_chunk()
        cur = self.current
        cur["bytes"] += int(enc.byte_len)
        cur["frames"] += 1
        cur["data_rows"] += int(enc.data_rows)
        if cur["first_rel_ns"] is None:
            cur["first_rel_ns"] = int(rel_ns)
        cur["last_rel_ns"] = int(rel_ns)
        if entry is not None:
            if cur["first_frame_index"] is None:
                cur["first_frame_index"] = int(entry.i)
                cur["first_seq"] = int(entry.seq)
            cur["last_frame_index"] = int(entry.i)
            cur["last_seq"] = int(entry.seq)

    def close_chunk(self):
        if self.current is None:
            return
        cur = self.current
        self.records.append({
            "part": self.part_no, "file": self.file_name, "table": self.table_index,
            "bytes": int(cur["bytes"]), "data_rows": int(cur["data_rows"]), "frames": int(cur["frames"]),
            "header_rows": 1, "sha256": "",
            "first_frame_index": cur["first_frame_index"], "last_frame_index": cur["last_frame_index"],
            "first_seq": cur["first_seq"], "last_seq": cur["last_seq"],
            "first_host_rel_s": (cur["first_rel_ns"] / 1e9 if cur["first_rel_ns"] is not None else None),
            "last_host_rel_s": (cur["last_rel_ns"] / 1e9 if cur["last_rel_ns"] is not None else None),
        })
        self.current = None
        self.file_name = ""

    def oversize_warnings(self, enc: EncodedFrame) -> list:
        return []

    def abort(self):
        self.current = None


# ---------------------------------------------------------------------------
# Parent lock & temp cleanup | ZH: 父目录提交锁与临时清理
# ---------------------------------------------------------------------------
def _acquire_parent_lock(parent: Path, timeout: float = 8.0):
    "ZH: 目标父目录级独占锁（.arrayreader_csv_export.lock），用于提交前重查与原子改名；仅清理过期锁。 EN: Parent-directory exclusive lock (.arrayreader_csv_export.lock) for recheck + atomic rename at commit; only clears stale locks."
    lock_path = parent / LOCK_NAME
    deadline = time.monotonic() + float(timeout)
    fd = None
    while time.monotonic() < deadline:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{os.getpid()}:{time.time()}".encode("ascii"))
            except OSError:
                pass
            return fd, lock_path
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > 120.0:
                    lock_path.unlink()
                    continue
            except OSError:
                pass
            time.sleep(0.03)
        except OSError as exc:
            raise CsvExportError("target_not_writable", f"cannot create export lock in target directory: {exc}")
    raise CsvExportError("target_busy", "another CSV export is committing to this directory; try again")


def _release_parent_lock(fd, lock_path: Path):
    try:
        os.close(fd)
    except Exception:
        pass
    try:
        lock_path.unlink()
    except Exception:
        pass


def _cleanup_temp(tmp_dir: Optional[Path], parent: Optional[Path]):
    "ZH: 只删除本任务在目标父目录中创建的 .ar_csv_tmp_* 临时目录。 EN: Remove only the task-owned .ar_csv_tmp_* staging directory under the target parent."
    if tmp_dir is None or parent is None:
        return
    try:
        if tmp_dir.name.startswith(TMP_PREFIX) and tmp_dir.parent == parent and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Metadata / manifest | ZH: 元数据与清单
# ---------------------------------------------------------------------------
def _naming_time_info(source_info: dict) -> dict:
    rec = dict(source_info or {})
    start_dt = None
    for key in ("started_utc", "created_utc"):
        raw = rec.get(key)
        if not raw:
            continue
        try:
            text = str(raw).strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            start_dt = datetime.fromisoformat(text).astimezone()
            break
        except Exception:
            continue
    if start_dt is None:
        return {"mode": "local", "basis": "current time (record start missing)", "utc_offset_seconds": None}
    offset = start_dt.utcoffset()
    return {"mode": "local", "basis": "record start (started_utc/created_utc converted from UTC to local time)",
            "local_time": start_dt.strftime("%Y%m%d_%H%M%S"),
            "utc_offset_seconds": int(offset.total_seconds()) if offset is not None else None,
            "record_start_utc": str(rec.get("started_utc") or rec.get("created_utc") or "")}


def _plan_record_meta(plan: ExportPlan) -> dict:
    "ZH: 元数据 record 段：原始板端尺寸、输出/传感器尺寸、坐标空间、映射与传感器/曲线/接线/路径/补偿/速率快照（不含本机路径）。 EN: Metadata record section: raw board size, output/sensor size, coordinate space and mapping plus sensor/curve/wiring/path/compensation/rate snapshots (no local paths)."
    rec = dict(plan.source)
    mp = dict(plan.mapping or {})
    sc = dict(mp.get("sensor_context") or plan.sensor_context or {})
    rec.update({
        "board_raw_size": {"rows": int(plan.raw_rows), "cols": int(plan.raw_cols)},
        "output_size": {"rows": int(plan.output_rows or plan.rows), "cols": int(plan.output_cols or plan.cols)},
        "sensor_size": mp.get("sensor_size") or {"rows": int(plan.output_rows or plan.rows), "cols": int(plan.output_cols or plan.cols)},
        "coordinate_space": plan.coordinate_space,
        "mapping_applied": bool(plan.mapping_applied),
        "mapping": mp,
        "sensor": sc.get("sensor"), "profile": sc.get("profile"), "curve": sc.get("curve"),
        "wiring": sc.get("wiring"), "path": sc.get("path"), "compensation": sc.get("compensation"),
        "rate": sc.get("rate"), "unused_vs_bad": sc.get("unused_vs_bad"),
        "resistance_compensation_applied": bool(sc.get("resistance_compensation_applied", False)),
    })
    return rec


def _build_metadata_doc(*, plan: ExportPlan, sel: Selection, source, chunks: list, actual: dict,
                        estimate: Optional[dict], mode: str, name: str, metadata_file: str,
                        export_id: str, exported_utc: str, runtime_warnings: list) -> dict:
    "ZH: 构建同名元数据/清单 JSON：schema、记录 ID、仿真标记、几何、方向、采集与导出设置、标定 ID/版本/方法、质量定义、列分组、分卷键范围与实际行数；不含本机用户路径。 EN: Build the same-name metadata/manifest JSON: schema, record id, sim flag, geometry, direction, capture/export settings, calibration id/version/method, quality definitions, column groups, chunk key ranges and actual rows; contains no local user paths."
    W = coord_width(plan.rows, plan.cols)
    builder = RowBuilder(plan, source)
    pressure_meta = builder.pressure.metadata()
    map_note = str((plan.mapping or {}).get("coordinate_note") or "")
    coordinate_keys = []
    if plan.layout == "long":
        coordinate_keys = ["row1", "col1"]
        coord_note = "row1/col1 are 1-based logical row/column numbers in the exported coordinate space"
    elif plan.layout == "matrix":
        coordinate_keys = ["row1"]
        coord_note = f"row1 contains labels like R01 (1-based, width {W}); column headers C01_* are 1-based logical columns; source frame identity columns are repeated on every matrix row"
    else:
        coord_note = f"wide column names use R{{row:0{W}d}}C{{col:0{W}d}} 1-based logical coordinates with the same row-major order as the exported matrix (direction FWD/REV is preserved, never transposed)"
    if map_note:
        coord_note = map_note + "; " + coord_note
    output = {
        "mode": mode, "name": sanitize_free_text(name, limit=160),
        "directory": (sanitize_free_text(name, limit=160) if mode == "directory" else ""),
        "csv_files": [c["file"] for c in chunks],
        "metadata_file": metadata_file,
    }
    doc = {
        "schema": SCHEMA,
        "kind": "manifest" if mode == "directory" else "metadata",
        "export_id": export_id,
        "exported_utc": exported_utc,
        "record": _plan_record_meta(plan),
        "naming_time_zone": _naming_time_info(plan.source),
        "export": {
            "content": plan.content, "layout": plan.layout, "measures": list(plan.measures),
            "include_unwrapped": bool(plan.include_unwrapped),
            "coordinate_space": plan.coordinate_space,
            "mapping_applied": bool(plan.mapping_applied),
            "raw_geometry": {"rows": int(plan.raw_rows), "cols": int(plan.raw_cols)},
            "output_geometry": {"rows": int(plan.output_rows or plan.rows), "cols": int(plan.output_cols or plan.cols)},
            "mapping_ref": "record.mapping",
            "unused_vs_bad": ((plan.mapping or {}).get("sensor_context") or {}).get("unused_vs_bad"),
            "rate": ((plan.mapping or {}).get("sensor_context") or {}).get("rate"),
            "selection": {
                "content": plan.content, "layout": plan.layout,
                "points_count": len(plan.points),
                "points": ([[int(r), int(c)] for r, c in plan.points] if plan.content == "points" else None),
                "rows": ([int(plan.matrix_rows[0]), int(plan.matrix_rows[1])] if plan.matrix_rows is not None else None),
                "cols": ([int(plan.matrix_cols[0]), int(plan.matrix_cols[1])] if plan.matrix_cols is not None else None),
                "frame_index": plan.range_resolved.get("target_frame_index") if plan.content == "frame" else None,
                "requested": plan.selection.get("range") if isinstance(plan.selection, dict) else None,
            },
            "range": plan.range_resolved,
            "extraction": plan.extraction,
            "sampling": {"label": plan.extraction.get("label"), "sampled": bool(plan.sampled),
                         "note": "sampled, not averaged; extraction intervals are not dropped frames"},
            "chunk_policy": sel.chunks.to_dict(),
            "format": {"encoding": "utf-8-sig", "bom": True, "delimiter": ",", "line_ending": "CRLF",
                       "decimal": "dot", "csv_quoting": "RFC4180-style; data cells are numeric/ASCII/ISO and never free text",
                       "header_rows_per_chunk": 1},
            "time_definitions": TIME_DEFINITIONS,
            "column_groups": {
                "frame_keys": list(plan.frame_keys),
                "coordinate_keys": coordinate_keys,
                "coordinate_note": coord_note,
                "measures": {
                    "ohm": {"wide_suffix": "ohm", "long_column": "resistance_ohm", "unit": "ohm", "decimals": "at most 3, trimmed", "source": "R16 LUT decode; blank for invalid/reserved/saturated/over-range; 0 ohm is valid"},
                    "code": {"wide_suffix": "code", "long_column": "code", "unit": "u16", "source": "raw R16 code as unsigned integer"},
                    "quality": {"wide_suffix": "quality", "long_column": "quality", "unit": "enum", "values": list(r16.QUALITY_CODES), "source": "stable ASCII enum, independent of UI language"},
                    "pressure": {"wide_suffix": "kPa", "long_column": "pressure_kPa", "unit": "kPa", "decimals": "at most 6, trimmed", "source": "recording-time calibration snapshot + recorded method; blank when invalid/out of range/no calibration"},
                },
            },
            "tables": [],
            "row_count": {
                "formula": plan.row_formula,
                "data_rows": int(actual.get("data_rows", plan.data_rows)),
                "frames": int(actual.get("frames", plan.output_frames)),
                "range_hit_frames": int(plan.range_hit_frames),
                "note": "wide: frames; long: frames x exported points; matrix: frames x selected rows x tables; gaps are never filled and extraction never adds rows",
            },
            "quality_definitions": dict(QUALITY_DEFINITIONS),
            "pressure": pressure_meta,
            "missing_frames": {
                "seq_gaps": int(plan.range_resolved.get("seq_gaps") or 0),
                "estimated_missing_frames": int(plan.range_resolved.get("missing_frames_est") or 0),
                "identical_timestamps": int(plan.range_resolved.get("identical_timestamps") or 0),
                "nonuniform_timestamps": bool(plan.range_resolved.get("nonuniform_timestamps", False)),
                "note": "drops are described by seq/time/quality; no rows are inserted, no zero filling, no carry-forward; intervals produced by extraction are NOT dropped frames",
            },
            "excel": plan.excel,
            "warnings": list(plan.warnings) + list(runtime_warnings),
        },
        "estimate": None,
        "actual": dict(actual),
        "output": output,
        "chunks": chunks,
    }
    for t in plan.tables:
        doc["export"]["tables"].append({k: v for k, v in t.items()})
    if estimate:
        est = {k: v for k, v in estimate.items()}
        est["estimate_only"] = True
        doc["estimate"] = est
    return doc

# ---------------------------------------------------------------------------
# Commit | ZH: 临时目录校验与原子提交
# ---------------------------------------------------------------------------
def _commit_staged(tmp_dir: Path, target_ref: dict, *, mode: str, name: str, first_chunk_file: str,
                   metadata_enabled: bool, metadata_tmp: Optional[Path], hooks: ExportHooks) -> dict:
    """ZH: 在父目录锁内重查目标并原子改名：单卷→<name>.csv(+<name>.metadata.json)；多卷/多表→<name>/ 目录。
    绝不覆盖已有文件；失败只清理本次自有产物。
    EN: Under the parent lock, re-check targets and rename atomically: single volume -> <name>.csv
    (+ <name>.metadata.json); multi-volume/multi-table -> <name>/ directory. Never overwrites; on failure only
    own outputs are removed."""
    parent = target_ref["parent"]
    final_csv = target_ref["target_csv"]
    final_meta = target_ref["target_meta"]
    final_dir = target_ref["target_dir"]
    lock_fd = None
    lock_path = None
    moved = []
    try:
        lock_fd, lock_path = _acquire_parent_lock(parent)
        if hooks.before_commit is not None:
            hooks.before_commit({"parent": str(parent), "name": name, "mode": mode,
                                 "target_csv": str(final_csv), "target_meta": str(final_meta),
                                 "target_dir": str(final_dir)})
        if not parent.is_dir():
            raise CsvExportError("parent_missing", "export directory disappeared before commit (removable drive disconnected?)")
        if mode == "single_file":
            if final_csv.exists() or (metadata_enabled and final_meta.exists()):
                raise CsvExportError("target_exists",
                                     "target appeared before commit; nothing was overwritten",
                                     {"suggested_name": suggest_available_name(parent, name)})
            src_csv = tmp_dir / first_chunk_file
            try:
                os.rename(src_csv, final_csv)
                moved.append(final_csv)
                if metadata_enabled and metadata_tmp is not None:
                    os.rename(metadata_tmp, final_meta)
                    moved.append(final_meta)
            except OSError as exc:
                for m in moved:
                    try:
                        m.unlink()
                    except OSError:
                        pass
                if isinstance(exc, FileExistsError) or final_csv.exists() or (metadata_enabled and final_meta.exists()):
                    raise CsvExportError("target_exists", "target appeared before commit; nothing was overwritten",
                                         {"suggested_name": suggest_available_name(parent, name)})
                raise
            return {"mode": "single_file", "csv_paths": [str(final_csv)],
                    "metadata_path": (str(final_meta) if metadata_enabled else ""), "manifest_path": ""}
        # directory mode | ZH: 多卷目录模式
        if final_dir.exists():
            raise CsvExportError("target_exists",
                                 "target directory appeared before commit; nothing was overwritten",
                                 {"suggested_name": suggest_available_name(parent, name)})
        try:
            os.rename(tmp_dir, final_dir)
        except OSError:
            if final_dir.exists():
                raise CsvExportError("target_exists", "target directory appeared before commit; nothing was overwritten",
                                     {"suggested_name": suggest_available_name(parent, name)})
            raise
        return {"mode": "directory", "csv_paths": [], "metadata_path": "", "manifest_path": str(final_dir / "manifest.json")}
    finally:
        if lock_fd is not None:
            _release_parent_lock(lock_fd, lock_path)


def _fsync_file(path: Path):
    try:
        with open(path, "rb") as fh:
            os.fsync(fh.fileno())
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Export runtime | ZH: 导出运行时
# ---------------------------------------------------------------------------
def _run_export(source, plan: ExportPlan, sel: Selection, target_ref: Optional[dict], *,
                hooks: ExportHooks, cancel_event, progress_cb, estimate: Optional[dict],
                count_only: bool) -> ExportResult:
    start = _hook_now(hooks)
    started_real = time.monotonic()
    parent = target_ref["parent"] if target_ref is not None else None
    name = target_ref["name"] if target_ref is not None else (sel.content or "export")
    builder = RowBuilder(plan, source)
    limits = sel.chunks.limits()
    tables = plan.tables
    n_tables = len(tables)
    units_total = int(plan.output_frames)
    runtime_warnings = []
    seen_warn = set()
    state = {"units_done": 0, "rows_done": 0, "current_frame_index": None, "phase": "exporting"}
    tmp_dir = None
    states = []
    last_emit = [0.0]
    last_space = [started_real]
    last_unchanged_check = [0]
    digest = _plan_digest(plan)
    experiment_duration_s = plan.range_resolved.get("experiment_duration_s")

    def _bytes_written() -> int:
        total = 0
        for st in states:
            total += sum(int(r.get("bytes") or 0) for r in st.records)
            if st.current is not None:
                total += int(st.current.get("bytes") or 0)
        return int(total)

    def _chunks_done() -> int:
        return sum(len(st.records) for st in states)

    def _chunks_open() -> int:
        return sum(1 for st in states if st.current is not None)

    def _snapshot(phase: str = "exporting", message: str = "") -> dict:
        elapsed = max(0.0, _hook_now(hooks) - start)
        done = int(state["units_done"])
        total = int(units_total)
        bytes_w = _bytes_written()
        speed = None
        eta = None
        if elapsed >= 0.15 and done >= 2 and not count_only:
            speed = done / elapsed
            remaining = max(0, total - done)
            eta = (remaining / speed) if speed > 0 else None
        elif elapsed >= 0.15 and done >= 2 and count_only:
            speed = done / elapsed
            remaining = max(0, total - done)
            eta = (remaining / speed) if speed > 0 else None
        return {
            "phase": phase, "frames_done": done, "frames_total": total,
            "data_rows_done": int(state["rows_done"]), "data_rows_total": int(plan.data_rows),
            "bytes_written": bytes_w,
            "bytes_total_estimate": (int(estimate.get("estimated_bytes")) if estimate else None),
            "chunks_done": _chunks_done(), "current_chunk": _chunks_done() + max(1, _chunks_open()) if total else _chunks_done(),
            "chunks_total_estimate": (int(estimate.get("estimated_chunks")) if estimate else None),
            "units_kind": plan.units_kind, "current_frame_index": state["current_frame_index"],
            "speed_frames_per_s": (round(speed, 3) if speed is not None else None),
            "speed_bytes_per_s": (round(bytes_w / elapsed, 1) if elapsed > 0 else None),
            "eta_s": (round(eta, 2) if eta is not None else None),
            "elapsed_s": round(elapsed, 4), "message": message,
            "count_only": bool(count_only),
        }

    def _emit(force: bool = False, phase: str = "exporting", message: str = ""):
        if progress_cb is None:
            return
        now_r = time.monotonic()
        if not force and (now_r - last_emit[0]) < 0.1:
            return
        last_emit[0] = now_r
        try:
            progress_cb(_snapshot(phase, message))
        except Exception:
            pass

    def _check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise _Cancelled()

    def _check_space(reason: str):
        if count_only or estimate is None or target_ref is None:
            return
        now_r = time.monotonic()
        if reason == "interval" and (now_r - last_space[0]) < 1.0:
            return
        last_space[0] = now_r
        free_now = _hook_free_bytes(hooks, target_ref["parent"])
        if free_now is None:
            return
        remaining_units = max(0, units_total - int(state["units_done"]))
        ratio = (remaining_units / units_total) if units_total else 0.0
        est_total = int(estimate.get("estimated_bytes") or 0)
        remaining_est = int(est_total * ratio) + 4096
        required = int(math.ceil(remaining_est * (1.0 + SPACE_MARGIN_RATIO)))
        if int(free_now) < required:
            raise CsvExportError("insufficient_space",
                                 "free space dropped below the remaining estimate during export; aborted and removed task temp files",
                                 {"free_bytes": int(free_now), "required_bytes": required, "reason": reason})

    def _add_warning(w: dict):
        key = (w.get("code"), w.get("table"))
        if key not in seen_warn:
            seen_warn.add(key)
            runtime_warnings.append(w)

    class _Done(Exception):
        pass

    try:
        _check_cancel()
        source.check_unchanged("start")
        if not count_only:
            try:
                tmp_dir = parent / f"{TMP_PREFIX}{uuid.uuid4().hex[:12]}"
                os.mkdir(tmp_dir)
            except FileExistsError:
                tmp_dir = parent / f"{TMP_PREFIX}{uuid.uuid4().hex[:16]}"
                os.mkdir(tmp_dir)
            except OSError as exc:
                raise CsvExportError("target_not_writable", f"cannot create staging directory in export folder: {exc}")
            states = [_ChunkState(tmp_dir, ti + 1, n_tables, t, limits, hooks) for ti, t in enumerate(tables)]
        else:
            states = [_CountChunkState(ti + 1, n_tables, t, limits) for ti, t in enumerate(tables)]
        cached = None
        first_unit_done = False
        avg_bytes_est = list(estimate.get("avg_frame_bytes") or []) if estimate else []
        avg_rows_est = list(estimate.get("avg_rows_per_frame") or []) if estimate else []
        use_avg = bool(count_only and estimate and len(avg_bytes_est) == n_tables and len(avg_rows_est) == n_tables)
        _emit(force=True, message="exporting")
        if plan.content == "temperature":
            unit_iter = _iter_selected_events(source, plan)
        else:
            unit_iter = _iter_selected(source, plan)
        for hit in unit_iter:
            _check_cancel()
            if count_only:
                if cached is None:
                    pass
            entry = None
            rel_ns = int(hit["rel_ns"])
            if plan.content == "temperature":
                ev = hit["event"]
                if use_avg:
                    rem_rows = max(1, int(plan.data_rows) - int(state["rows_done"]))
                    rows_i = rem_rows if (int(state["units_done"]) == units_total - 1) else min(rem_rows, max(1, int(round(float(avg_rows_est[0])))))
                    encs = [EncodedFrame(rows=[], byte_len=max(1, int(round(float(avg_bytes_est[0])))), data_rows=rows_i)]
                elif count_only and cached is not None:
                    encs = [EncodedFrame(rows=[], byte_len=cached[0][0], data_rows=cached[0][1])]
                else:
                    enc = builder.encode_event(ev, rel_ns)
                    encs = [enc]
                    if count_only:
                        cached = [(enc.byte_len, enc.data_rows)]
                state["current_frame_index"] = None
            else:
                entry = hit["entry"]
                rel_ns = int(hit["rel_ns"])
                state["current_frame_index"] = int(entry.i)
                if use_avg:
                    encs = [EncodedFrame(rows=[], byte_len=max(1, int(round(float(avg_bytes_est[ti])))), data_rows=max(1, int(round(float(avg_rows_est[ti]))))) for ti in range(n_tables)]
                elif count_only and cached is not None:
                    encs = [EncodedFrame(rows=[], byte_len=cached[ti][0], data_rows=cached[ti][1]) for ti in range(n_tables)]
                else:
                    codes = source.read_codes(entry)
                    encs = builder.encode_frame(entry, codes, hit["unwrap_us"])
                    if count_only:
                        cached = [(e.byte_len, e.data_rows) for e in encs]
            for ti, st in enumerate(states):
                enc = encs[ti]
                if _should_rotate(limits, st.header_bytes, st.current, enc.byte_len, enc.data_rows, rel_ns):
                    st.close_chunk()
                    _emit(force=True, message="chunk closed")
                if st.current is None:
                    _check_space("chunk")
                    for w in st.oversize_warnings(enc):
                        _add_warning(w)
                st.add(enc, entry, rel_ns)
            state["units_done"] += 1
            state["rows_done"] += sum(int(e.data_rows) for e in encs)
            last_unchanged_check[0] += 1
            if last_unchanged_check[0] >= 32:
                last_unchanged_check[0] = 0
                source.check_unchanged("export")
            _check_space("interval")
            if hooks.after_frame is not None:
                try:
                    hooks.after_frame(int(state["units_done"]), int(entry.i) if entry is not None else int(state["units_done"]) - 1)
                except Exception:
                    pass
            _emit()
        for st in states:
            st.close_chunk()
        _check_cancel()
        source.check_unchanged("end")
        state["phase"] = "committing"
        _emit(force=True, phase="committing", message="verifying and committing")
        if state["units_done"] != units_total or state["rows_done"] != plan.data_rows:
            raise CsvExportError("verify_failed",
                                 f"processed {state['units_done']} units / {state['rows_done']} rows but plan expected {units_total} / {plan.data_rows}")
        chunks = []
        ch_index = 0
        for st in states:
            for rec in st.records:
                ch_index += 1
                rec2 = dict(rec)
                rec2["index"] = ch_index
                rec2["key_range"] = {"frame_index": [rec.get("first_frame_index"), rec.get("last_frame_index")],
                                     "seq": [rec.get("first_seq"), rec.get("last_seq")]}
                chunks.append(rec2)
        csv_bytes = sum(int(c["bytes"]) for c in chunks)
        elapsed = max(0.0, _hook_now(hooks) - start)
        exported_utc = _now_iso()
        if count_only:
            actual = {"counted": True, "frames": int(state["units_done"]), "data_rows": int(state["rows_done"]),
                      "chunks": len(chunks), "csv_bytes": csv_bytes, "bytes": csv_bytes,
                      "elapsed_s": round(elapsed, 4), "exported_utc": exported_utc,
                      "byte_model": "per-unit bytes use estimate sample widths (first/mid/last/evenly spaced real serializations); frame-table rows are exact; temperature rows are distributed across events",
                      "note": "counted mode writes no files; it is a streaming capacity/row-boundary verification for synthetic sources, not a real export"}
            res = ExportResult(ok=True, code="counted", status="counted", message="counted (no files written)",
                               dry_run=True, name=str(name), target_dir="", mode="counted",
                               csv_files=[], csv_paths=[], metadata_path="", manifest_path="",
                               chunks=chunks, frames_exported=int(state["units_done"]),
                               data_rows=int(state["rows_done"]), files_count=0,
                               bytes_written=csv_bytes, total_bytes=csv_bytes, elapsed_s=elapsed,
                               experiment_duration_s=experiment_duration_s,
                               estimated_bytes=(int(estimate.get("estimated_bytes")) if estimate else None),
                               actual=actual, warnings=list(plan.warnings) + runtime_warnings,
                               plan_digest=digest, exported_utc=exported_utc)
            _emit(force=True, phase="done", message="counted")
            return res
        # determine layout mode | ZH: 确定输出布局
        single = (len(chunks) == 1 and n_tables == 1 and len(states) == 1)
        mode = "single_file" if single else "directory"
        metadata_enabled = bool(sel.metadata) or mode == "directory"
        metadata_file = (f"{name}.metadata.json" if mode == "single_file" else "manifest.json") if metadata_enabled else ""
        # rewrite chunk file names in metadata to final relative names | ZH: 元数据中的最终文件名
        meta_chunks = []
        for c in chunks:
            c2 = dict(c)
            if mode == "single_file":
                c2["file"] = f"{name}.csv"
            meta_chunks.append(c2)
        actual = {
            "frames": int(state["units_done"]), "data_rows": int(state["rows_done"]),
            "chunks": len(chunks), "csv_files": len(meta_chunks), "files": len(meta_chunks) + (1 if metadata_enabled else 0),
            "csv_bytes": csv_bytes, "metadata_bytes": 0, "total_bytes": csv_bytes,
            "elapsed_s": round(elapsed, 4), "exported_utc": exported_utc,
            "experiment_duration_s": experiment_duration_s,
            "throughput_frames_per_s": round(state["units_done"] / elapsed, 2) if elapsed > 0 else None,
            "throughput_bytes_per_s": round(csv_bytes / elapsed, 1) if elapsed > 0 else None,
            "estimated_bytes": (int(estimate.get("estimated_bytes")) if estimate else None),
            "estimate_only": True,
        }
        export_id = uuid.uuid4().hex
        meta_payload = None
        if metadata_enabled:
            meta_bytes = 0
            for _ in range(5):
                actual["metadata_bytes"] = int(meta_bytes)
                actual["total_bytes"] = int(csv_bytes + meta_bytes)
                if estimate and estimate.get("estimated_bytes"):
                    est_b = int(estimate["estimated_bytes"])
                    actual["estimate_error_ratio"] = round((actual["total_bytes"] - est_b) / est_b, 5) if est_b else None
                doc = _build_metadata_doc(plan=plan, sel=sel, source=source, chunks=meta_chunks, actual=dict(actual),
                                          estimate=estimate, mode=mode, name=name, metadata_file=metadata_file,
                                          export_id=export_id, exported_utc=exported_utc, runtime_warnings=runtime_warnings)
                payload = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                if len(payload) == meta_bytes:
                    meta_payload = payload
                    break
                meta_bytes = len(payload)
                meta_payload = payload
            else:
                actual["metadata_bytes"] = len(meta_payload or b"")
                actual["total_bytes"] = int(csv_bytes + actual["metadata_bytes"])
            mpath = tmp_dir / ("meta.json" if mode == "single_file" else "manifest.json")
            with open(mpath, "xb") as fh:
                fh.write(meta_payload or b"")
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
        # commit | ZH: 提交
        first_chunk_file = chunks[0]["file"]
        commit_info = _commit_staged(tmp_dir, target_ref, mode=mode, name=name,
                                     first_chunk_file=first_chunk_file, metadata_enabled=metadata_enabled,
                                     metadata_tmp=(tmp_dir / ("meta.json" if mode == "single_file" else "manifest.json")) if metadata_enabled else None,
                                     hooks=hooks)
        # post-commit verification | ZH: 提交后核对文件大小与元数据
        csv_paths = []
        metadata_path = ""
        manifest_path = ""
        try:
            if mode == "single_file":
                csv_paths = [Path(commit_info["csv_paths"][0])]
                metadata_path = commit_info.get("metadata_path", "")
                for c, cp in zip(meta_chunks, csv_paths):
                    if not cp.is_file() or cp.stat().st_size != int(c["bytes"]):
                        raise CsvExportError("verify_failed", f"committed file size mismatch: {cp.name}")
                if metadata_path and Path(metadata_path).stat().st_size != int(actual["metadata_bytes"]):
                    raise CsvExportError("verify_failed", "committed metadata size mismatch")
            else:
                final_dir = Path(commit_info["manifest_path"]).parent
                manifest_path = commit_info["manifest_path"]
                for c in meta_chunks:
                    cp = final_dir / c["file"]
                    if not cp.is_file() or cp.stat().st_size != int(c["bytes"]):
                        raise CsvExportError("verify_failed", f"committed chunk size mismatch: {c['file']}")
                    csv_paths.append(cp)
                if metadata_enabled and not Path(manifest_path).is_file():
                    raise CsvExportError("verify_failed", "committed manifest missing")
        except Exception:
            # remove only outputs we just committed | ZH: 仅移除本次刚提交的产物
            try:
                if mode == "single_file":
                    for cp in csv_paths:
                        try:
                            cp.unlink()
                        except OSError:
                            pass
                    if metadata_path:
                        try:
                            Path(metadata_path).unlink()
                        except OSError:
                            pass
                else:
                    mp = commit_info.get("manifest_path", "")
                    if mp:
                        _cleanup_committed_dir(Path(mp).parent, parent)
            except Exception:
                pass
            raise
        _cleanup_temp(tmp_dir, parent)
        res = ExportResult(ok=True, code="exported", status="exported", message="exported",
                           dry_run=False, cancelled=False, target_dir=str(parent), name=str(name), mode=mode,
                           csv_files=[c["file"] for c in meta_chunks],
                           csv_paths=[str(x) for x in csv_paths],
                           metadata_path=str(metadata_path or ""), manifest_path=str(manifest_path or ""),
                           chunks=meta_chunks, frames_exported=int(state["units_done"]),
                           data_rows=int(state["rows_done"]),
                           files_count=len(meta_chunks) + (1 if metadata_enabled else 0),
                           bytes_written=csv_bytes, total_bytes=int(actual["total_bytes"]),
                           elapsed_s=elapsed, experiment_duration_s=experiment_duration_s,
                           estimated_bytes=(int(estimate.get("estimated_bytes")) if estimate else None),
                           actual=dict(actual), warnings=list(plan.warnings) + runtime_warnings,
                           plan_digest=digest, exported_utc=exported_utc)
        _emit(force=True, phase="done", message="exported")
        return res
    except _Cancelled:
        for st in states:
            st.abort()
        _cleanup_temp(tmp_dir, parent)
        elapsed = max(0.0, _hook_now(hooks) - start)
        return ExportResult(ok=False, code="cancelled", status="cancelled", message="export cancelled by user",
                            cancelled=True, target_dir=(str(parent) if parent is not None else ""), name=str(name),
                            frames_exported=int(state["units_done"]), data_rows=int(state["rows_done"]),
                            elapsed_s=elapsed, experiment_duration_s=experiment_duration_s,
                            warnings=list(plan.warnings) + runtime_warnings, plan_digest=digest,
                            exported_utc=_now_iso())
    except CsvExportError as exc:
        for st in states:
            st.abort()
        _cleanup_temp(tmp_dir, parent)
        elapsed = max(0.0, _hook_now(hooks) - start)
        return ExportResult(ok=False, code=exc.code, status="failed", message=exc.message,
                            target_dir=(str(parent) if parent is not None else ""), name=str(name),
                            frames_exported=int(state["units_done"]), data_rows=int(state["rows_done"]),
                            elapsed_s=elapsed, experiment_duration_s=experiment_duration_s,
                            warnings=list(plan.warnings) + runtime_warnings, details=dict(exc.details),
                            plan_digest=digest, exported_utc=_now_iso())
    except OSError as exc:
        for st in states:
            st.abort()
        _cleanup_temp(tmp_dir, parent)
        if exc.errno == errno.ENOSPC:
            code = "disk_full"
            msg = "disk full while writing export; task temp files were removed"
        elif exc.errno in (errno.EACCES, errno.EPERM):
            code = "write_permission_denied"
            msg = "permission denied while writing export; task temp files were removed"
        elif exc.errno == errno.ENOENT:
            code = "target_unavailable"
            msg = "export folder or drive disappeared while writing; task temp files were removed"
        else:
            code = "io_error"
            msg = f"I/O error while writing export: {exc}"
        elapsed = max(0.0, _hook_now(hooks) - start)
        return ExportResult(ok=False, code=code, status="failed", message=msg,
                            target_dir=(str(parent) if parent is not None else ""), name=str(name),
                            frames_exported=int(state["units_done"]), data_rows=int(state["rows_done"]),
                            elapsed_s=elapsed, experiment_duration_s=experiment_duration_s,
                            warnings=list(plan.warnings) + runtime_warnings,
                            details={"errno": exc.errno, "error": str(exc)}, plan_digest=digest,
                            exported_utc=_now_iso())
    except Exception as exc:
        for st in states:
            st.abort()
        _cleanup_temp(tmp_dir, parent)
        elapsed = max(0.0, _hook_now(hooks) - start)
        return ExportResult(ok=False, code="internal_error", status="failed",
                            message=f"{type(exc).__name__}: {exc}",
                            target_dir=(str(parent) if parent is not None else ""), name=str(name),
                            frames_exported=int(state["units_done"]), data_rows=int(state["rows_done"]),
                            elapsed_s=elapsed, experiment_duration_s=experiment_duration_s,
                            warnings=list(plan.warnings) + runtime_warnings, plan_digest=digest,
                            exported_utc=_now_iso())


def _cleanup_committed_dir(final_dir: Path, parent: Path):
    "ZH: 提交后校验失败时仅清理本次提交的同名目录（必须已在本任务输出清单内且位于父目录下）。 EN: On post-commit verification failure remove only the just-committed output directory under the parent."
    try:
        if final_dir.parent == parent and final_dir.is_dir() and not final_dir.name.startswith(TMP_PREFIX):
            shutil.rmtree(final_dir, ignore_errors=True)
    except Exception:
        pass


def export_csv(source, selection, target_dir=None, name=None, *, plan: Optional[ExportPlan] = None,
               estimate: Optional[dict] = None, hooks: Optional[ExportHooks] = None,
               cancel_event=None, progress_cb: Optional[Callable[[dict], None]] = None,
               count_only: bool = False) -> ExportResult:
    """ZH: 执行导出（默认写盘；count_only=True 时仅按首单元行宽计数、不写任何文件，用于合成均匀数据容量核算）。
    预检失败（目标冲突/Excel 未确认/空间不足/空选）抛 CsvExportError；运行期失败/取消返回 ok=False 的 ExportResult。
    不会自动追加到最近记录，也不会修改源记录/草稿/播放位置。
    EN: Run an export (writes files by default; count_only=True only counts rows/bytes using the first-unit width and
    writes nothing, for synthetic uniform-data capacity accounting). Pre-flight failures (target conflict / Excel not
    acknowledged / not enough space / empty selection) raise CsvExportError; runtime failures/cancel return an
    ExportResult with ok=False. Never touches Recent, source records, drafts or playback state."""
    hooks = hooks or ExportHooks()
    sel = selection if isinstance(selection, Selection) else Selection.from_dict(selection)
    sel = sel.normalized()
    if plan is None:
        plan = build_plan(source, sel)
    if not count_only:
        if plan.excel.get("any_warning") and not sel.excel_ack:
            raise CsvExportError("excel_limit_ack_required",
                                 "export exceeds Excel worksheet limits; explicit confirmation is required",
                                 {"excel": plan.excel})
        if target_dir is None or name is None:
            raise CsvExportError("invalid_target", "target_dir and name are required for a real export")
        target = validate_target(target_dir, name, source=source, hooks=hooks)
        if not target["ok"]:
            raise CsvExportError(target["code"], target["message"], target)
        target_ref = {"parent": Path(target["parent"]), "name": target["name"],
                      "target_csv": Path(target["target_csv"]), "target_meta": Path(target["target_meta"]),
                      "target_dir": Path(target["target_dir"])}
        if estimate is None:
            estimate = estimate_export(source, plan, target["parent"], hooks=hooks)
        free = estimate.get("free_bytes")
        if free is not None and int(estimate.get("required_bytes") or 0) > int(free):
            raise CsvExportError("insufficient_space",
                                 f"not enough free space: need about {int(estimate['required_bytes'])} bytes (estimate + 10% margin), available {int(free)}; choose another folder, shorten the range, reduce points or use extraction",
                                 {"estimate": estimate})
    else:
        target_ref = None
        if estimate is None:
            estimate = estimate_export(source, plan, None, hooks=hooks)
    return _run_export(source, plan, sel, target_ref, hooks=hooks, cancel_event=cancel_event,
                       progress_cb=progress_cb, estimate=estimate, count_only=bool(count_only))

# ---------------------------------------------------------------------------
# Background job | ZH: 后台导出任务
# ---------------------------------------------------------------------------
class ExportJob:
    """ZH: 线程友好的后台导出任务：在后台线程构建计划/估算/导出，线程安全快照供 UI 轮询，
    支持取消（逐帧检查）与等待；不阻塞 GUI 线程。close_source=True 时任务结束关闭源句柄。
    EN: Thread-friendly background export job: builds plan/estimate/export on a worker thread and exposes a
    thread-safe snapshot for UI polling, cancellation (checked per frame) and wait(); never blocks the GUI thread.
    With close_source=True the source handle is closed when the job finishes."""

    def __init__(self, source, selection, target_dir, name, *, plan: Optional[ExportPlan] = None,
                 estimate: Optional[dict] = None, hooks: Optional[ExportHooks] = None,
                 close_source: bool = False):
        self.source = source
        self.selection = selection
        self.target_dir = str(target_dir) if target_dir is not None else None
        self.name = name
        self.plan = plan
        self.estimate = estimate
        self.hooks = hooks or ExportHooks()
        self.close_source = bool(close_source)
        self.cancel_event = threading.Event()
        self.result: Optional[ExportResult] = None
        self._thread: Optional[threading.Thread] = None
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._snapshot = {
            "phase": "idle", "frames_done": 0, "frames_total": None, "data_rows_done": 0,
            "data_rows_total": None, "bytes_written": 0, "bytes_total_estimate": None,
            "chunks_done": 0, "current_chunk": 0, "chunks_total_estimate": None,
            "units_kind": "frames", "current_frame_index": None, "speed_frames_per_s": None,
            "speed_bytes_per_s": None, "eta_s": None, "elapsed_s": 0.0, "message": "", "count_only": False,
        }

    def _set(self, **kw):
        with self._lock:
            self._snapshot.update(kw)

    def snapshot(self) -> dict:
        "ZH: 返回最近一次进度快照的副本（线程安全）。 EN: Return a copy of the latest progress snapshot (thread-safe)."
        with self._lock:
            return dict(self._snapshot)

    def cancel(self):
        self.cancel_event.set()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> "ExportJob":
        if self._thread is not None:
            return self
        self._thread = threading.Thread(target=self.run, name="csv-export-job", daemon=True)
        self._thread.start()
        return self

    def wait(self, timeout: Optional[float] = None) -> Optional[ExportResult]:
        self._done.wait(timeout)
        return self.result

    def join(self, timeout: Optional[float] = None):
        if self._thread is not None:
            self._thread.join(timeout)

    def run(self) -> ExportResult:
        started = time.monotonic()
        plan = self.plan
        try:
            self._set(phase="preparing", message="planning")
            if plan is None:
                plan = build_plan(self.source, self.selection)
                self.plan = plan
            self._set(phase="preparing", frames_total=int(plan.output_frames),
                      data_rows_total=int(plan.data_rows), units_kind=plan.units_kind)
            est = self.estimate
            if est is None:
                est = estimate_export(self.source, plan, self.target_dir, hooks=self.hooks)
                self.estimate = est
            self._set(phase="exporting", bytes_total_estimate=int(est.get("estimated_bytes") or 0),
                      chunks_total_estimate=int(est.get("estimated_chunks") or 0),
                      elapsed_s=round(time.monotonic() - started, 4))

            def on_progress(p: dict):
                self._set(**p)

            res = export_csv(self.source, self.selection, self.target_dir, self.name, plan=plan,
                             estimate=est, hooks=self.hooks, cancel_event=self.cancel_event,
                             progress_cb=on_progress)
        except CsvExportError as exc:
            elapsed = time.monotonic() - started
            res = ExportResult(ok=False, code=exc.code,
                               status=("cancelled" if exc.code == "cancelled" else "failed"),
                               message=exc.message, details=dict(exc.details),
                               target_dir=str(self.target_dir or ""), name=str(self.name or ""),
                               elapsed_s=elapsed,
                               experiment_duration_s=(plan.range_resolved.get("experiment_duration_s") if plan else None),
                               plan_digest=(_plan_digest(plan) if plan else {}), exported_utc=_now_iso())
        except Exception as exc:
            elapsed = time.monotonic() - started
            res = ExportResult(ok=False, code="internal_error", status="failed",
                               message=f"{type(exc).__name__}: {exc}",
                               target_dir=str(self.target_dir or ""), name=str(self.name or ""),
                               elapsed_s=elapsed,
                               experiment_duration_s=(plan.range_resolved.get("experiment_duration_s") if plan else None),
                               plan_digest=(_plan_digest(plan) if plan else {}), exported_utc=_now_iso())
        finally:
            if self.close_source:
                try:
                    self.source.close()
                except Exception:
                    pass
        self.result = res
        phase = "done" if res.ok else ("cancelled" if (res.cancelled or res.code == "cancelled") else "failed")
        snap = self.snapshot()
        self._set(phase=phase, message=res.message or res.code,
                  frames_done=(res.frames_exported if res.ok else snap.get("frames_done", 0)),
                  data_rows_done=(res.data_rows if res.ok else snap.get("data_rows_done", 0)),
                  bytes_written=(res.bytes_written if res.ok else snap.get("bytes_written", 0)),
                  elapsed_s=round(float(res.elapsed_s or (time.monotonic() - started)), 4))
        self._done.set()
        return res


# ---------------------------------------------------------------------------
# Reading exports back | ZH: 读回导出结果（按清单/键还原）
# ---------------------------------------------------------------------------
def load_export_manifest(target) -> Optional[dict]:
    "ZH: 读取同名元数据 JSON（单卷）或目录内 manifest.json（多卷/多表）；无元数据返回 None。 EN: Read the same-name metadata JSON (single file) or manifest.json inside the directory (multi-volume/table); None if absent."
    try:
        p = Path(target)
    except Exception:
        return None
    candidates = []
    if p.is_dir():
        candidates.append(p / "manifest.json")
    elif p.name.endswith(".metadata.json") or p.suffix.lower() == ".json":
        candidates.append(p)
    elif p.suffix.lower() == ".csv":
        candidates.append(p.with_name(p.stem + ".metadata.json"))
    for c in candidates:
        try:
            if c.is_file():
                doc = json.loads(c.read_text(encoding="utf-8-sig"))
                if isinstance(doc, dict) and doc.get("schema") == SCHEMA:
                    return doc
        except Exception:
            continue
    return None


def _export_csv_paths(target) -> list:
    p = Path(target)
    if p.is_dir():
        doc = load_export_manifest(p)
        if doc is None:
            raise CsvExportError("not_an_export", f"no manifest.json in export directory {p.name}")
        base = p
        return [base / ch["file"] for ch in (doc.get("chunks") or [])]
    if p.suffix.lower() == ".csv":
        return [p]
    doc = load_export_manifest(p)
    if doc is None:
        raise CsvExportError("not_an_export", "not an export metadata/manifest file")
    base = p.parent
    if doc.get("kind") == "manifest" or doc.get("output", {}).get("mode") == "directory":
        base = base / (doc.get("output", {}).get("directory") or p.parent.name)
    return [base / ch["file"] for ch in (doc.get("chunks") or [])]


def iter_export_rows(target) -> Iterator[dict]:
    """ZH: 按清单中的分卷顺序流式读回导出 CSV（跳过每卷 BOM/表头），逐行产出 {列名: 字符串}；
    可用于按 frame_index/seq/row1/col1 键合并与还原。
    EN: Stream an exported CSV back in manifest chunk order (skipping each chunk BOM/header), yielding
    {column: string} rows; usable to merge/restore by frame_index/seq/row1/col1 keys."""
    for cp in _export_csv_paths(target):
        if not cp.is_file():
            raise CsvExportError("source_missing", f"export chunk missing: {cp.name}")
        with open(cp, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            if not header:
                continue
            for row in reader:
                if not row:
                    continue
                if len(row) < len(header):
                    row = row + [""] * (len(header) - len(row))
                yield dict(zip(header, row))


def source_summary(source) -> dict:
    "ZH: 来源公开摘要（不含本机路径）。 EN: Public source summary (no local paths)."
    return source.summary()


__all__ += [
    "ExportPlan", "ExportResult", "ExportJob", "build_plan", "estimate_export", "validate_target",
    "export_csv", "build_preview", "load_export_manifest", "iter_export_rows", "source_summary",
    "RowBuilder", "EncodedFrame", "sanitize_free_text", "csv_escape",
    "MAPPING_SCHEMA", "SENSOR_CONTEXT_SCHEMA", "COORDINATE_SPACES", "MappingResolution", "resolve_export_mapping",
]
