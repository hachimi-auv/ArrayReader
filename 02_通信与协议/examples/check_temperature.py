"""Host/firmware test vectors for INFO and temperature. Python 3.9+. No hardware."""
from pathlib import Path
from dataclasses import replace
from fractions import Fraction
import struct

from protocol_v1 import Frame, Stream, read_info, delta32, matrix_codes
from check_v1 import probe

GET_TEMP, TEMP = 0x07, 0x87
DESC, HEAD, ENTRY = map(struct.Struct, ("<BBH", "<IB", "<BBhI"))
L1 = bytes.fromhex("20 05 01 01 01 e8 03")
VERSIONS = b"\x01\x051.2.0\x02\x07V1-mini"


def require(ok):
    if not ok:
        raise ValueError("invalid metadata or temperature response")


def sources(info):
    blocks = [v for k, v in info["tlv"] if k == 0x20]
    if not blocks or info["minor"] < 1:
        return {}
    value = blocks[0]
    require(len(blocks) == 1 and 5 <= len(value) <= 65 and value[0] == 1
            and (len(value) - 1) % DESC.size == 0)
    result = {}
    for key, kind, period in DESC.iter_unpack(value[1:]):
        require(0 < key and key not in result and 100 <= period <= 60000)
        result[key] = (kind, period)
    return result


def get_info(role=1, extra=L1, version=VERSIONS):
    base = probe(role)
    return replace(base, payload=b"\x01" + base.payload[1:] + version + extra)


def semantic_fields(info):
    out = []
    for tag in (1, 2):
        values = [v for k, v in info["tlv"] if k == tag]
        if not values:
            out.append(None)
            continue
        require(len(values) == 1 and 0 < len(values[0]) <= 64)
        value = values[0].decode("utf-8")
        require(value.isprintable())
        out.append(value)
    return tuple(out)  # Raw text only. Production host validates SemVer separately.


def response(*rows, boot=123, seq=42, now=1_000_000):
    return Frame(TEMP, seq=seq, us=now, payload=HEAD.pack(boot, len(rows))
                 + b"".join(ENTRY.pack(*row) for row in rows))


def decode(frame, info, role=1, seq=42, elapsed_us=0):
    require(frame.kind == TEMP and frame.sid == 0 and frame.seq == seq
            and role == info["role"] and len(frame.payload) >= HEAD.size)
    boot, count = HEAD.unpack_from(frame.payload)
    declared = sources(info)
    require(boot == info["boot"] and count == len(declared) and count > 0
            and len(frame.payload) == HEAD.size + ENTRY.size * count)
    out = {}
    for key, status, value, sample in ENTRY.iter_unpack(frame.payload[HEAD.size:]):
        require(key in declared and key not in out)
        if status:
            out[key] = (status if status <= 6 else 3, None)
            continue
        age = delta32(frame.us, sample)
        limit = max(3000000, declared[key][1] * 3000)
        if age >= 2**31 or age + elapsed_us > limit:
            out[key] = (6, None)
        else:
            out[key] = (0, value)
    return out


def estimate_celsius(ts, ref, refcal, c1, c2, revision):
    require(revision in ("Y", "V") and c1 != c2)
    require(all(0 < n < 65535 for n in (ts, ref, refcal, c1, c2)))
    t2 = {"Y": 110, "V": 130}[revision]
    return 30 + (Fraction(ts * refcal, ref) - c1) * (t2 - 30) / (c2 - c1)


def reject(func, *args, **kwargs):
    try:
        func(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError("malformed or mismatched input accepted")


def check():
    legacy = read_info(probe())
    assert not sources(legacy) and semantic_fields(legacy) == (None, None)
    info = read_info(get_info())
    assert sources(info) == {1: (1, 1000)}
    for role in (1, 2):
        actual = read_info(get_info(role))
        assert semantic_fields(actual) == ("1.2.0", "V1-mini")
        assert actual["key"] == info["key"] and actual["role"] == role
    reject(semantic_fields, read_info(get_info(version=VERSIONS * 2)))
    for malformed in (L1 * 2, L1[:-2] + b"\x00\x00", b"\x20\x01\x01",
                      bytes.fromhex("20 09 01 01 01 e8 03 01 02 e8 03")):
        reject(sources, read_info(get_info(extra=malformed)))
    print("INFO: USB1 + UART, old firmware, version fields, source TLV OK")

    query = Frame(GET_TEMP, seq=42)
    good = response((1, 0, 4230, 985000))
    assert len(query.pack()) == 18 and len(good.pack()) == 31
    assert decode(good, info) == {1: (0, 4230)}
    for val in (0, -785, 12345):
        assert decode(response((1, 0, val, 999000)), info)[1] == (0, val)
    for status in range(1, 7):
        assert decode(response((1, status, 0, 0)), info)[1] == (status, None)
    assert decode(good, info, elapsed_us=2985000)[1][0] == 0
    assert decode(good, info, elapsed_us=2985001)[1][0] == 6
    assert decode(replace(good, us=4000000), info)[1][0] == 6
    assert decode(response((1, 0, -20, 0xfffffff0), now=15), info)[1] == (0, -20)
    assert decode(response((1, 0, 0, 999), now=15), info)[1][0] == 6
    for bad in (replace(good, sid=1), replace(good, seq=43), response(),
                replace(good, payload=good.payload[:-1]), response((2, 0, 1, 1)),
                response((1, 0, 2, 1), boot=124)):
        reject(decode, bad, info)
    reject(decode, good, info, role=2)
    dual = read_info(get_info(extra=bytes.fromhex("20 09 01 01 01 e8 03 02 02 d0 07")))
    mixed = response((2, 0, -100, 999900), (1, 3, 0, 0))
    assert decode(mixed, dual) == {1: (3, None), 2: (0, -100)}
    reject(decode, response((1, 0, 0, 1), (1, 0, 0, 1)), dual)
    reject(decode, good, dual)
    print("TEMP: zero, negative, invalid, stale, wrap, boot, sid, seq, role, multi-source OK")

    matrix = Path(__file__).with_name("matrix_306.bin").read_bytes()
    assert len(matrix) == 306
    stream = Stream()
    stream.data_len = info["data_len"]
    buf = get_info().pack() + matrix + good.pack() + matrix
    result = []
    for i in range(0, len(buf), 7):
        result.extend(stream.feed(buf[i:i+7]))
    assert len(result) == 4 and result[2] == good
    assert result[1].pack() == result[3].pack() == matrix
    assert len(matrix_codes(result[1], info, 9)) == 144
    corrupt = bytearray(good.pack())
    corrupt[-1] ^= 1
    assert stream.feed(corrupt + good.pack()) == [good] and stream.bad_crc == 1
    print("R16: interleaved 306-byte DATA unchanged, chunking and CRC recovery OK")
    # Synthetic raw values. No measurement or device-accuracy claim.
    for rev, expected in (("Y", 70), ("V", 80)):
        assert estimate_celsius(20000, 16000, 16000, 18000, 22000, rev) == expected
        assert estimate_celsius(21000, 16800, 16000, 18000, 22000, rev) == expected
    reject(estimate_celsius, 1, 0, 1, 1, 2, "Y")
    reject(estimate_celsius, 1, 1, 1, 1, 1, "V")
    reject(estimate_celsius, 1, 1, 1, 1, 2, "?")
    print("Synthetic calibration math: Rev Y/V, VREF normalization, invalid values OK")
    for name, frame in (("INFO", get_info()), ("GET_TEMP", query), ("TEMP", good)):
        print(name, frame.pack().hex(" ").upper())


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Remove -O to run assertions")
    check()
