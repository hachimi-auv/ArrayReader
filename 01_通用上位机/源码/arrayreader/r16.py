"""R16 segmented resistance code (read-only reimplementation of shared spec).

Do not edit the shared vectors in 02_通信与协议.  This host-side copy is
validated against the same 65001 valid codes; reserved status codes keep
their meaning and are never silently shown as zero ohm.
"""
from __future__ import annotations
import math

import numpy as np

# (first code, start ohm, step ohm)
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
    "ok": "有效",
    "reserved": "保留码",
    "saturated": "饱和",
    "over_range": "超量程",
    "invalid": "无效",
}


def decode_ohms(code: int) -> float:
    """Decode a valid code to ohm; invalid/reserved codes return NaN."""
    if not 0 <= code <= MAX_CODE:
        return math.nan
    for base, start, step in reversed(SEGMENTS):
        if code >= base:
            return start + (code - base) * step
    return math.nan


def encode_ohms(ohms) -> int:
    """Nearest-code encoding; half-step rounds up.  None/invalid -> INVALID."""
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

# numeric quality ids: 0 ok, 1 reserved, 2 saturated, 3 over_range, 4 invalid
_QMAP = [0] * 65001 + [1] * (RESERVED_LAST - RESERVED_FIRST + 1) + [2, 3, 4]
QUALITY_ID = np.asarray(_QMAP, dtype=np.uint8)
QUALITY_CODES = ("ok", "reserved", "saturated", "over_range", "invalid")


def decode_codes(codes) -> np.ndarray:
    """Vector decode: return float array in ohm, NaN where code is not valid."""
    arr = np.asarray(codes, dtype=np.uint16)
    return R16_LUT[arr]


def quality_codes(codes) -> np.ndarray:
    arr = np.asarray(codes, dtype=np.uint16)
    return QUALITY_ID[arr]


def valid_mask(codes) -> np.ndarray:
    return (np.asarray(codes, dtype=np.uint16) <= MAX_CODE)


def format_ohm(ohm: float) -> str:
    """Human readable resistance with 3-4 significant digits."""
    if ohm is None or (isinstance(ohm, float) and math.isnan(ohm)):
        return "—"
    if ohm < 1000:
        return f"{ohm:.1f} Ω"
    if ohm < 1_000_000:
        return f"{ohm / 1000:.3f} kΩ"
    return f"{ohm / 1_000_000:.3f} MΩ"
