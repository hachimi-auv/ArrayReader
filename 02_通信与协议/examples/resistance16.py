"""12×12 电阻矩阵的 16 位传输参考实现，仅依赖 Python 标准库。

输入单位为 Ω。只对最终电阻量化一次，先做零点、线阻及增益校正。
发送顺序为行优先、小端序 144 个 uint16，只包含 288 字节数据区。
帧头、CRC、握手、USB 和串口驱动由应用层实现。此文件不控制硬件。
运行 python resistance16.py 可验证所有有效码以及常见边界。
"""
import math
import struct

# 每段为 (首码, 起始电阻 Ω, 步长 Ω)，各段上界与下一段连续。
SEGMENTS = (
    (0,     0,          0.125),
    (32000, 4000,       1),
    (53000, 25000,      25),
    (56000, 100000,     250),
    (59600, 1000000,    2500),
    (63200, 10000000,   50000),
)
MAX_CODE = 65000
MAX_OHMS = 100_000_000
SATURATED = 0xFFFD  # 前端饱和，不能用该采样反推电阻
OVER_RANGE = 0xFFFE  # 超出经标定的可测范围或编码上限
INVALID = 0xFFFF  # 无效或丢样
PAYLOAD = struct.Struct("<144H")


def encode_ohms(ohms):
    """非负有限数按最近值编码，恰好半格时进一。测量无效请直接写状态码。"""
    if ohms is None or not math.isfinite(ohms) or ohms < 0:
        return INVALID
    if ohms > MAX_OHMS:
        return OVER_RANGE
    for base, start, step in reversed(SEGMENTS):
        if ohms >= start:
            return base + math.floor((ohms - start) / step + 0.5)
    raise AssertionError("unreachable")


def decode_ohms(code):
    """状态码和保留码返回 NaN。保留原始 code 供上位机辨识故障类别。"""
    if not 0 <= code <= MAX_CODE:
        return math.nan
    for base, start, step in reversed(SEGMENTS):
        if code >= base:
            return float(start + (code - base) * step)
    raise AssertionError("unreachable")


def unpack_matrix(payload):
    """返回 144 个码及其对应的电阻，索引为 12*行号+列号，行列号从 0 开始。"""
    codes = PAYLOAD.unpack(payload)
    return codes, tuple(map(decode_ohms, codes))


def self_check():
    assert PAYLOAD.size == 288
    prev = -1
    for code in range(MAX_CODE + 1):
        r = decode_ohms(code)
        assert r > prev and encode_ohms(r) == code
        if code:
            assert encode_ohms((r + prev) / 2) == code
        prev = r
    assert prev == MAX_OHMS
    assert encode_ohms(5_000_000) == 61200
    assert encode_ohms(10_000_000) == 63200
    assert encode_ohms(MAX_OHMS + 1) == OVER_RANGE
    assert all(encode_ohms(x) == INVALID for x in (-1, None, math.inf, math.nan))
    assert all(math.isnan(decode_ohms(x)) for x in range(MAX_CODE + 1, 65536))
    raw = [16000, 61200, 63200, SATURATED, OVER_RANGE, INVALID] * 24
    b = PAYLOAD.pack(*raw)
    codes, vals = unpack_matrix(b)
    assert b[:2] == bytes((0x80, 0x3E))
    assert list(codes) == raw and vals[:3] == (2000, 5_000_000, 10_000_000)
    assert all(math.isnan(x) for x in vals[3:6])
    print("OK: 65001 codes, 65000 midpoints, reserved codes and 288-byte matrix")


if __name__ == "__main__":
    self_check()
