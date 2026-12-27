"""ZH: R16 分段电阻码（共享规范的只读重实现）。不要修改 02_通信与协议 的共享向量。
本主机端副本对相同的 65001 个有效码做了验证；保留状态码保留其含义，绝不悄悄显示为 0 Ω。

EN: R16 segmented resistance code (read-only reimplementation of shared spec).
Do not edit the shared vectors in 02_通信与协议.  This host-side copy is
validated against the same 65001 valid codes; reserved status codes keep
their meaning and are never silently shown as zero ohm.
"""
from __future__ import annotations
from .i18n import tr as _tr
import math

import numpy as np

# (first code, start ohm, step ohm) | ZH: （第一个代码，起始欧姆，步进欧姆）
SEGMENTS = (
    (0, 0.0, 0.125),
    (32000, 4000.0, 1.0),
    (53000, 25000.0, 25.0),
    (56000, 100000.0, 250.0),
    (59600, 1000000.0, 2500.0),
    (63200, 10000000.0, 50000.0),
)
MAX_CODE = 65000
MAX_OHMS = 100_000_000.0
SATURATED = 0xFFFD
OVER_RANGE = 0xFFFE
INVALID = 0xFFFF
RESERVED_FIRST = 65001
RESERVED_LAST = 0xFFFC

QUALITY_LABEL = {
    "ok": _tr("msg.ad385d382a9a"),
    "reserved": _tr("msg.6a453c4f2a68"),
    "saturated": _tr("msg.a0ff816aaed7"),
    "over_range": _tr("msg.e965d8d91936"),
    "invalid": _tr("msg.eb645ab4619f"),
}


def decode_ohms(code: int) -> float:
    "ZH: 将有效代码解码为欧姆；无效/保留代码返回 NaN。\n\nEN: Decode a valid code to ohm; invalid/reserved codes return NaN."
    if not 0 <= code <= MAX_CODE:
        return math.nan
    for base, start, step in reversed(SEGMENTS):
        if code >= base:
            return start + (code - base) * step
    return math.nan


def encode_ohms(ohms) -> int:
    "ZH: 最近代码编码；半步向上舍入。  无/无效 -> 无效。\n\nEN: Nearest-code encoding; half-step rounds up.  None/invalid -> INVALID."
    if ohms is None or not isinstance(ohms, (int, float)) or not math.isfinite(ohms) or ohms < 0:
        return INVALID
    if ohms > MAX_OHMS:
        return OVER_RANGE
    for base, start, step in reversed(SEGMENTS):
        if ohms >= start:
            return base + math.floor((ohms - start) / step + 0.5)
    return INVALID


def quality_of(code: int) -> str:
    if code <= MAX_CODE:
        return "ok"
    if code == SATURATED:
        return "saturated"
    if code == OVER_RANGE:
        return "over_range"
    if code == INVALID:
        return "invalid"
    return "reserved"


# Lookup tables (65536 entries) used for whole-matrix vector decoding.
R16_LUT = np.full(65536, np.nan, dtype=np.float64)
for _c in range(MAX_CODE + 1):
    R16_LUT[_c] = decode_ohms(_c)

# numeric quality ids: 0 ok, 1 reserved, 2 saturated, 3 over_range, 4 invalid | ZH: 数字质量 ID：0 正常，1 保留，2 饱和，3 超出范围，4 无效
_QMAP = [0] * 65001 + [1] * (RESERVED_LAST - RESERVED_FIRST + 1) + [2, 3, 4]
QUALITY_ID = np.asarray(_QMAP, dtype=np.uint8)
QUALITY_CODES = ("ok", "reserved", "saturated", "over_range", "invalid")


def decode_codes(codes) -> np.ndarray:
    "ZH: 向量解码：返回浮点数组（欧姆、NaN），其中代码无效。\n\nEN: Vector decode: return float array in ohm, NaN where code is not valid."
    arr = np.asarray(codes, dtype=np.uint16)
    return R16_LUT[arr]


def quality_codes(codes) -> np.ndarray:
    arr = np.asarray(codes, dtype=np.uint16)
    return QUALITY_ID[arr]


def valid_mask(codes) -> np.ndarray:
    return (np.asarray(codes, dtype=np.uint16) <= MAX_CODE)


def format_ohm(ohm: float) -> str:
    "ZH: 具有 3-4 位有效数字的人类可读电阻。\n\nEN: Human readable resistance with 3-4 significant digits."
    if ohm is None or (isinstance(ohm, float) and math.isnan(ohm)):
        return "—"
    if ohm < 1000:
        return f"{ohm:.1f} Ω"
    if ohm < 1_000_000:
        return f"{ohm / 1000:.3f} kΩ"
    return f"{ohm / 1_000_000:.3f} MΩ"
