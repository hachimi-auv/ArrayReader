"""Generate Python-reference protocol fixtures for the web protocol core tests.

ZH: 用桌面参考实现（arrayreader/protocol.py、r16.py、rate_config.py 与 examples/）
    生成逐字节 / 逐码 / 逐速率对照夹具。仅离线运行，不接触硬件。
EN: Generate byte/code/rate parity fixtures from the desktop reference implementation
    (arrayreader/protocol.py, r16.py, rate_config.py and examples/). Offline only; no hardware.

Usage (from web/):
    python tests/fixtures/protocol/generate_python_truth.py

Outputs are deterministic (no timestamps). Run from any CWD.
"""
from __future__ import annotations

import array
import binascii
import hashlib
import json
import math
import shutil
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def find_platform() -> Path:
    for candidate in (HERE, *HERE.parents):
        if (candidate / "02_通信与协议").is_dir():
            return candidate
    raise SystemExit("Cannot locate platform root containing 02_通信与协议")


PLATFORM = Path(__import__("os").environ.get("ARRAYREADER_PLATFORM", str(find_platform())))
DESKTOP_SRC = PLATFORM / "01_通用上位机" / "源码"
EXAMPLES = PLATFORM / "02_通信与协议" / "examples"
for p in (str(DESKTOP_SRC), str(EXAMPLES)):
    if p not in sys.path:
        sys.path.insert(0, p)

from arrayreader import protocol as DP  # noqa: E402
from arrayreader import r16 as R16  # noqa: E402
from arrayreader import rate_config as RC  # noqa: E402
import protocol_v1 as V1  # noqa: E402
import resistance16 as R16_REF  # noqa: E402
from check_v1 import probe  # noqa: E402


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(name: str, data) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    (HERE / name).write_text(text, encoding="utf-8", newline="\n")


def hexs(b: bytes) -> str:
    return b.hex(" ").upper()


def frame_dict(frame, *, with_payload: bool = False) -> dict:
    out = {
        "kind": frame.kind,
        "name": DP.TYPE_NAMES.get(frame.kind, f"0x{frame.kind:02X}"),
        "sid": frame.sid,
        "seq": frame.seq,
        "us": frame.us,
        "payload_len": len(frame.payload),
        "frame_len": len(frame.pack()),
        "frame_hex": frame.pack().hex().upper(),
    }
    if with_payload:
        out["payload_hex"] = frame.payload.hex().upper()
    return out


# --------------------------------------------------------------------------- #
# 1. Copy binary fixtures | ZH: 复制二进制夹具
# --------------------------------------------------------------------------- #
BINARIES = ["matrix_306.bin", "dialogue.bin", "sim_2x3_both.bin", "sim_24x40_both.bin"]
for name in BINARIES:
    src = EXAMPLES / name
    dst = HERE / name
    if not src.is_file():
        raise SystemExit(f"missing example fixture: {src}")
    if src.resolve() != dst.resolve():
        shutil.copyfile(src, dst)
    assert dst.read_bytes() == src.read_bytes()

# --------------------------------------------------------------------------- #
# 2. R16: full 65536-code truth tables | ZH: R16 全 65536 码真值表
# --------------------------------------------------------------------------- #
MAX_CODE = R16.MAX_CODE  # 65000
assert R16.MAX_CODE == 65000 and R16_REF.MAX_CODE == 65000
eighth_ohm: list[int] = []
for code in range(MAX_CODE + 1):
    ohms = R16.decode_ohms(code)
    ref = R16_REF.decode_ohms(code)
    assert math.isfinite(ohms) and ohms == ref, (code, ohms, ref)
    eighth = round(ohms * 8.0)
    assert eighth / 8.0 == ohms, (code, ohms, eighth)
    assert R16.quality_of(code) == "ok"
    eighth_ohm.append(eighth)
assert len(eighth_ohm) == 65001
assert eighth_ohm[0] == 0 and eighth_ohm[-1] == 100_000_000 * 8
decode_blob = struct.pack("<%dI" % len(eighth_ohm), *eighth_ohm)
(HERE / "r16_decode_eighth_ohm.bin").write_bytes(decode_blob)

quality_ids = bytearray(65536)
quality_counts = {name: 0 for name in R16.QUALITY_CODES}
for code in range(65536):
    q = R16.quality_of(code)
    qid = R16.QUALITY_CODES.index(q)
    assert int(R16.QUALITY_ID[code]) == qid, (code, q, int(R16.QUALITY_ID[code]))
    quality_ids[code] = qid
    quality_counts[q] += 1
    if code > MAX_CODE:
        assert math.isnan(R16.decode_ohms(code)) and math.isnan(R16_REF.decode_ohms(code))
        assert R16_REF.decode_ohms(code) != R16_REF.decode_ohms(code)
assert quality_counts == {"ok": 65001, "reserved": 532, "saturated": 1, "over_range": 1, "invalid": 1}
(HERE / "r16_quality_id.bin").write_bytes(bytes(quality_ids))

ENCODE_INPUTS = [
    None, 0, -0.0, -0.001, 0.0624, 0.0625, 0.0626, 0.124, 0.125, 0.249, 0.25,
    1.0, 1.0625, 3.999, 3.999999, 4.0, 1999.5, 3999.875, 3999.999, 4000.0,
    4000.499, 4000.5, 52500.0, 52512.5, 52512.49, 99999.9, 100000.0, 100000.1,
    112500.0, 999750.0, 1000000.0, 1000125.0, 1000124.9, 9_997_500.0,
    10_000_000.0, 10_000_000.1, 10_025_000.0, 50_000_000.0, 99_999_999.9,
    100_000_000.0, 100_000_000.1, 5_000_000.0, 1e7, 2e4, 2.5e4, 1e5, 1e6,
    1234.5678, -1, float("nan"), float("inf"), float("-inf"),
]
ENCODE_VECTORS = []
for value in ENCODE_INPUTS:
    if isinstance(value, float) and math.isnan(value):
        token = "NaN"
    elif isinstance(value, float) and math.isinf(value):
        token = "-Infinity" if value < 0 else "Infinity"
    elif value is None:
        token = "null"
    else:
        token = None
    if token is None:
        expected = R16.encode_ohms(value)
        assert R16_REF.encode_ohms(value) == expected, (value, expected)
    else:
        expected = R16.INVALID
    ENCODE_VECTORS.append({"input": token if token is not None else value, "expected": expected})

MIDPOINT_CHECKS = []
for code in (1, 31999, 32000, 32001, 52999, 53000, 55999, 56000, 59599, 59600, 63199, 63200, 65000):
    r = R16.decode_ohms(code)
    prev = R16.decode_ohms(code - 1) if code else r
    mid = (r + prev) / 2.0 if code else 0.0
    assert R16.encode_ohms(r) == code
    if code:
        assert R16.encode_ohms(mid) == code
    MIDPOINT_CHECKS.append({"code": code, "ohms": r, "previous_ohms": prev, "midpoint": mid, "encode": code})

FORMAT_OHM_INPUTS = [None, 0.0, 0.5, 125.0, 999.875, 1000.0, 2000.0, 3999.875, 4000.0, 24999.0, 52500.0, 99975.0, 100000.0, 5_000_000.0, 10_000_000.0, 100_000_000.0]
FORMAT_OHM = [{"input": ("NaN" if v is None else v), "expected": R16.format_ohm(v)} for v in FORMAT_OHM_INPUTS]
assert R16.format_ohm(float("nan")) == "—"

r16_meta = {
    "generatedBy": "tests/fixtures/protocol/generate_python_truth.py",
    "sources": {
        "desktopR16": {"path": "01_通用上位机/源码/arrayreader/r16.py", "sha256": sha256_file(DESKTOP_SRC / "arrayreader" / "r16.py")},
        "sharedR16": {"path": "02_通信与协议/examples/resistance16.py", "sha256": sha256_file(EXAMPLES / "resistance16.py")},
    },
    "segments": [{"base": b, "startOhms": s, "stepOhms": st} for b, s, st in R16.SEGMENTS],
    "maxCode": R16.MAX_CODE,
    "maxOhms": R16.MAX_OHMS,
    "saturated": R16.SATURATED,
    "overRange": R16.OVER_RANGE,
    "invalid": R16.INVALID,
    "reservedFirst": R16.RESERVED_FIRST,
    "reservedLast": R16.RESERVED_LAST,
    "qualityNames": list(R16.QUALITY_CODES),
    "qualityCounts": quality_counts,
    "decodeTable": {
        "file": "r16_decode_eighth_ohm.bin",
        "format": "uint32 little-endian, one entry for each code 0..65000, value = decoded ohms * 8 (exact integer; all valid codes are multiples of 0.125 ohm)",
        "entries": len(eighth_ohm),
        "bytes": len(decode_blob),
        "sha256": hashlib.sha256(decode_blob).hexdigest(),
    },
    "qualityTable": {
        "file": "r16_quality_id.bin",
        "format": "uint8, one entry for each code 0..65535; 0 ok, 1 reserved, 2 saturated, 3 over_range, 4 invalid",
        "entries": 65536,
        "bytes": 65536,
        "sha256": hashlib.sha256(bytes(quality_ids)).hexdigest(),
    },
    "encodeVectors": ENCODE_VECTORS,
    "midpointChecks": MIDPOINT_CHECKS,
    "formatOhm": FORMAT_OHM,
}
write_json("r16_vectors.json", r16_meta)

# --------------------------------------------------------------------------- #
# 3. Rate model vectors | ZH: 帧率模型对照向量
# --------------------------------------------------------------------------- #
PARSE_CASES = [
    ("123.456", {}), ("123.456", {"lang": "en-US"}), ("500", {}), ("520.833", {}),
    ("0.001", {}), ("0", {}), ("0", {"allow_zero": True}), ("0.000", {}),
    ("0.000", {"allow_zero": True}), ("123.450", {}), (".5", {}), ("5.", {}),
    ("5.0000", {}), ("5.0001", {}), ("+5", {}), ("+.5", {}), (" 5 ", {}),
    ("1e3", {}), ("1E3", {}), ("1e-3", {}), ("NaN", {}), ("nan", {}), ("Infinity", {}),
    ("-Infinity", {}), ("-1", {}), ("-0", {}), ("1,000", {}), ("1 000", {}),
    ("1_000", {}), ("1'000", {}), ("1\u2019000", {}), ("1\uff0c000", {}),
    ("1.2.3", {}), ("..5", {}), ("1.2345", {}), ("1.2340", {}), ("123456789012345678901234567890", {}),
    ("4294967.295", {}), ("4294967.296", {}), ("4294967.2959", {}), ("abc", {}), ("", {}),
    ("   ", {}), ("5,5", {"lang": "de"}), ("123,456", {"lang": "de"}), ("1.234,5", {"lang": "de"}),
    ("123.456", {"lang": "de"}), ("5,", {"lang": "de"}), ("5.5", {"lang": "de"}),
    ("\t5", {}), ("5\n", {}), ("0x10", {}), ("1/2", {}), ("--5", {}),
]
parse_cases = []
for text, kwargs in PARSE_CASES:
    entry = {"text": text, **kwargs}
    try:
        mhz = RC.parse_rate_text(text, **kwargs)
        entry["expected"] = {"ok": True, "mhz": mhz}
    except RC.RateInputError as exc:
        entry["expected"] = {"ok": False, "code": exc.code}
    parse_cases.append(entry)

FORMAT_CASES = list(range(0, 12)) + [99, 100, 101, 110, 500, 999, 1000, 1001, 1010, 1100, 7500, 10000, 12345, 123450, 123456, 122549, 333300, 500000, 520833, 1000000, 4294967295, 4294966, 100000, 200000]
format_cases = [{"mhz": m, "expected": RC.format_mhz(m)} for m in FORMAT_CASES]
format_cases += [{"mhz": -1000, "expected": RC.format_mhz(-1000)}, {"mhz": -1, "expected": RC.format_mhz(-1)}]

PERIOD_CASES = [1, 10, 100, 200, 500, 750, 1000, 1001, 2000, 3333, 7500, 10000, 10001, 20000, 50000, 100000, 500000, 520833, 1000000, 123456, 1234567, 4294967295]
period_cases = [{"mhz": m, "expected": RC.format_frame_period(m)} for m in PERIOD_CASES]
assert RC.format_frame_period(7500) == "133.3 ms" and RC.format_frame_period(200) == "5 s"

PREVIEW_CASES = [(m, r) for m in (1, 2, 3) for r in (0, 1, 100, 10000, 123456, 500000, 520833, 1000000)]
l1_preview_cases = []
for mode, req in PREVIEW_CASES:
    actual, ticks = RC.l1_compute_actual_mhz(mode, req)
    l1_preview_cases.append({"mode": mode, "requestedMhz": req, "expectedActualMhz": actual, "expectedTicks": ticks})
assert RC.l1_compute_actual_mhz(2, 123456) == (122549, 102)

PRESET_CASES = [
    {"capMhz": 520833, "recent": [123456, 1000000, 500, 123456, 0, -5]},
    {"capMhz": 10000, "recent": []},
    {"capMhz": 0, "recent": [100]},
    {"capMhz": 500, "recent": [500, 100, 200]},
]
preset_cases = []
for case in PRESET_CASES:
    presets = RC.build_presets(case["capMhz"], case["recent"])
    preset_cases.append({**case, "expected": [{"mhz": p.mhz, "kind": p.kind} for p in presets]})

rate_vectors = {
    "generatedBy": "tests/fixtures/protocol/generate_python_truth.py",
    "sources": {
        "desktopRateConfig": {"path": "01_通用上位机/源码/arrayreader/rate_config.py", "sha256": sha256_file(DESKTOP_SRC / "arrayreader" / "rate_config.py")},
        "desktopProtocol": {"path": "01_通用上位机/源码/arrayreader/protocol.py", "sha256": sha256_file(DESKTOP_SRC / "arrayreader" / "protocol.py")},
    },
    "constants": {
        "mhzPerHz": RC.MHZ_PER_HZ,
        "protocolResolutionMhz": RC.PROTOCOL_RESOLUTION_MHZ,
        "protocolMaxMhz": RC.PROTOCOL_MAX_MHZ,
        "minContinuousMhz": RC.MIN_CONTINUOUS_MHZ,
        "defaultRateMhz": RC.DEFAULT_RATE_MHZ,
        "commonRateMhz": list(RC.COMMON_RATE_MHZ),
        "l1TimerTicksPerFrame": RC.L1_TIMER_TICKS_PER_FRAME,
        "l1ModeTickUs": {str(k): v for k, v in RC.L1_MODE_TICK_US.items()},
    },
    "parseCases": parse_cases,
    "formatCases": format_cases,
    "framePeriodCases": period_cases,
    "l1PreviewCases": l1_preview_cases,
    "presetCases": preset_cases,
}
write_json("rate_vectors.json", rate_vectors)

print("R16 truth tables + rate vectors written")
print("  decode table:", len(decode_blob), "bytes; quality table:", len(quality_ids), "bytes")

# --------------------------------------------------------------------------- #
# 4. Frame / command / fixture summaries | ZH: 帧与示例文件摘要
# --------------------------------------------------------------------------- #
def crc_hqx(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


CRC_CASES = [b"", b"\x00", b"\xff", b"A", b"123456789", bytes(range(256)), DP.MAGIC + bytes(14)]
crc_cases = [{"hex": d.hex().upper(), "crc": crc_hqx(d)} for d in CRC_CASES]
assert crc_hqx(b"123456789") == 0x29B1
assert len({d.hex() for d in CRC_CASES}) == len(CRC_CASES)

# Commands built with the desktop formal host encoders.
CMD_SPECS = [
    ("GET_INFO", DP.encode_get_info(1)),
    ("START_P2_500Hz", DP.encode_start(2, 123, 2, False, 1, 500000)),
    ("START_SINGLE", DP.encode_start(6, 123, 2, True, 1, 0)),
    ("START_DIR_FWD_SINGLE", DP.encode_start_dir(2, 123, 2, True, 1, 0, 9, 11, 7, 1)),
    ("START_DIR_REV_SINGLE", DP.encode_start_dir(4, 123, 2, True, 1, 0, 9, 11, 7, 2)),
    ("START_DIR_REV_10Hz", DP.encode_start_dir(8, 123, 2, False, 1, 10000, 9, 11, 7, 2)),
    ("STOP", DP.encode_stop(5, 9)),
    ("PING", DP.encode_ping(3, 9)),
    ("GET_STATUS", DP.encode_get_status(4)),
    ("GET_TEMP", DP.encode_get_temp(42)),
]
commands = []
for label, frame in CMD_SPECS:
    packed = frame.pack()
    assert V1.Frame(frame.kind, frame.sid, frame.seq, frame.us, frame.payload).pack() == packed
    assert DP.unpack_frame(packed).pack() == packed
    commands.append({"label": label, "packed": frame_dict(frame, with_payload=True)})
assert commands[0]["packed"]["frame_hex"] == "A55A0101000000000100000000000000577B"
assert commands[1]["packed"]["frame_hex"] == "A55A01020C00000002000000000000007B0000000200010020A107001A32"

# INFO frames (legacy probe, full L1 with version/mode/temp).
VERSION_TLVS = b"\x01\x051.2.0\x02\x07V1-mini"
L1_TEMP_TLV = bytes.fromhex("20 05 01 01 01 e8 03")
legacy_info = probe(role=1)
assert legacy_info.kind == DP.INFO and legacy_info.payload == DP.INFO_STRUCT.pack(0, 1, 1, bytes([1]) * 12, 123, 12, 12, 1, 1, 520833, 520833, 7) + bytes([0x90, 2, 0xAA, 0xBB])
full_info_payload = probe(role=1).payload[:1] + probe(role=1).payload[1:]
full_info_payload = b"\x01" + legacy_info.payload[1:] + VERSION_TLVS + DP.tlv(3, struct.pack("<BI", 1, 500000) + struct.pack("<BI", 2, 500000)) + L1_TEMP_TLV
full_info = DP.Frame(DP.INFO, 0, 1, 25000, full_info_payload)
parsed_full = DP.parse_info(full_info)
assert parsed_full.app_version == "1.2.0" and parsed_full.hw_revision == "V1-mini"
assert parsed_full.mode_table == ((1, 500000), (2, 500000))
assert [(d.source_id, d.kind, d.period_ms) for d in parsed_full.temp_sources] == [(1, 1, 1000)]

ack_frame = DP.Frame(DP.ACK, 9, 2, 30000, DP.ACK_STRUCT.pack(2, 0, 0, 500000))
status_frame = DP.Frame(DP.STATUS, 9, 4, 32950, DP.STATUS_STRUCT.pack(123, 1, 1, 2, 0, 1, 1, 0, 0, 0, 0, 500000))
temp_frame = DP.Frame(DP.TEMP, 0, 42, 1_000_000, DP.TEMP_HEAD.pack(123, 1) + DP.TEMP_ENTRY.pack(1, 0, 4230, 985000))
matrix_blob = (EXAMPLES / "matrix_306.bin").read_bytes()
matrix_frame = DP.unpack_frame(matrix_blob)
assert matrix_frame.kind == DP.DATA and matrix_frame.sid == 9 and matrix_frame.seq == 0 and matrix_frame.us == 31000
assert matrix_blob[-2:].hex().upper() == "0B1F"
assert len(matrix_blob) == 306
matrix_codes = struct.unpack("<144H", matrix_frame.payload)
assert matrix_codes[:9] == (16000, 32000, 53000, 61200, 63200, 65000, 65533, 65534, 65535)

FRAME_LIST = [
    ("INFO_LEGACY_L1", legacy_info),
    ("INFO_FULL_L1", full_info),
    ("ACK_START_OK", ack_frame),
    ("STATUS_CONTINUOUS", status_frame),
    ("TEMP_L1", temp_frame),
    ("DATA_MATRIX_306", matrix_frame),
]
frames = []
for label, frame in FRAME_LIST:
    frames.append({"label": label, **frame_dict(frame, with_payload=True)})

# Fixture summaries (all frames from examples/).
def summarize_example(name: str):
    path = EXAMPLES / name
    blob = path.read_bytes()
    parsed = V1.Stream().feed(blob)
    assert b"".join(f.pack() for f in parsed) == blob, name
    return {
        "file": name,
        "size": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "frames": [frame_dict(f) for f in parsed],
    }

dialogue = summarize_example("dialogue.bin")
assert dialogue["size"] == 602 and len(dialogue["frames"]) == 11
sim_2x3 = summarize_example("sim_2x3_both.bin")
assert sim_2x3["size"] == 428 and len(sim_2x3["frames"]) == 10
sim_24x40 = summarize_example("sim_24x40_both.bin")
assert sim_24x40["size"] == 4480 and len(sim_24x40["frames"]) == 10

# Expected logical R16 codes for both bidirectional fixtures.
def check_sim_fixture(summary, example_name: str):
    path = EXAMPLES / example_name
    frames = V1.Stream().feed(path.read_bytes())
    infos = [f for f in frames if f.kind == DP.INFO]
    data = [f for f in frames if f.kind == DP.DATA]
    assert len(infos) == 2 and len(data) == 2 and infos[0].payload == infos[1].payload
    info = V1.read_info(infos[0])
    mats = [V1.matrix_codes(frame, info, frame.sid) for frame in data]
    assert mats[0] == mats[1], "FWD and REV must restore the same logical matrix"
    return info, mats[0]

info_2x3, codes_2x3 = check_sim_fixture(sim_2x3, "sim_2x3_both.bin")
assert info_2x3["rows"] == 2 and info_2x3["cols"] == 3 and info_2x3["map_id"] == 9 and info_2x3["model"] == 0xFF01
assert codes_2x3 == (101, 102, 103, 201, 202, 203)
info_24x40, codes_24x40 = check_sim_fixture(sim_24x40, "sim_24x40_both.bin")
assert (info_24x40["rows"], info_24x40["cols"]) == (24, 40)
assert codes_24x40 == tuple(32000 + 6 * i for i in range(957)) + (65533, 65534, 65535)

# Expected per-frame payloads for the bidirectional fixtures.
def sim_data_details(example_name: str):
    frames = V1.Stream().feed((EXAMPLES / example_name).read_bytes())
    out = []
    for idx, f in enumerate(frames):
        d = frame_dict(f)
        if f.kind == DP.DATA:
            codes = struct.unpack("<%dH" % (len(f.payload) // 2), f.payload)
            d["codes_first"] = list(codes[:8])
            d["codes_last"] = list(codes[-6:])
        out.append(d)
    return out

frame_vectors = {
    "generatedBy": "tests/fixtures/protocol/generate_python_truth.py",
    "sources": {
        "desktopProtocol": {"path": "01_通用上位机/源码/arrayreader/protocol.py", "sha256": sha256_file(DESKTOP_SRC / "arrayreader" / "protocol.py")},
        "sharedProtocol": {"path": "02_通信与协议/examples/protocol_v1.py", "sha256": sha256_file(EXAMPLES / "protocol_v1.py")},
    },
    "crcCases": crc_cases,
    "commands": commands,
    "frames": frames,
    "matrix306": {
        "file": "matrix_306.bin",
        "size": len(matrix_blob),
        "sid": matrix_frame.sid,
        "seq": matrix_frame.seq,
        "us": matrix_frame.us,
        "crcBytes": matrix_blob[-2:].hex().upper(),
        "crcValue": crc_hqx(matrix_blob[:-2]),
        "frameHex": matrix_blob.hex().upper(),
        "payloadHex": matrix_frame.payload.hex().upper(),
        "codes": list(matrix_codes),
    },
    "fixtures": {
        "dialogue": {**dialogue, "frames": [frame_dict(f, with_payload=True) for f in V1.Stream().feed((EXAMPLES / "dialogue.bin").read_bytes())]},
        "sim_2x3_both": {
            **sim_2x3,
            "frames": sim_data_details("sim_2x3_both.bin"),
            "wiring": {"rows": [4, 1], "cols": [3, 0, 2]},
            "logicalCodes": list(codes_2x3),
            "directions": [1, 2],
            "sids": [31, 32],
        },
        "sim_24x40_both": {
            **sim_24x40,
            "frames": sim_data_details("sim_24x40_both.bin"),
            "wiring": {"rows": list(range(24)), "cols": list(range(24, 64))},
            "logicalCodesFirst": list(codes_24x40[:8]),
            "logicalCodesLast": list(codes_24x40[-6:]),
            "logicalCount": len(codes_24x40),
            "directions": [1, 2],
            "sids": [31, 32],
        },
    },
}
write_json("frame_vectors.json", frame_vectors)
print("frame vectors + fixture summaries written")

# --------------------------------------------------------------------------- #
# 5. Capability / rate-validation parity scenarios | ZH: 能力与速率校验场景
# --------------------------------------------------------------------------- #
FWD, REV = 1, 2
P2 = 2
UID_A = bytes.fromhex("0102030405060708090A0B0C")
UID_SIM_L1 = hashlib.sha256(b"L1-A").digest()[:12]
UID_BIDIR_64 = b"BIDIR-TEST" + struct.pack("<H", 64)
VERSION_PAIR = DP.tlv(1, b"1.2.0") + DP.tlv(2, b"V1-mini")
TEMP_L1 = bytes.fromhex("20 05 01 01 01 e8 03")
VERSION_FULL = VERSION_PAIR + TEMP_L1 + DP.tlv(0x90, b"\xaa\xbb")


def mode_tlv(entries):
    return DP.tlv(3, b"".join(struct.pack("<BI", m, v) for m, v in entries))


def bidir_tlvs(rows, cols, count, limits, profile=11, rev=7, flags=3, ver=1):
    meta = DP.BIDIR_META.pack(ver, flags, count, profile, rev)
    rp = struct.pack("<%dH" % len(rows), *rows)
    cp = struct.pack("<%dH" % len(cols), *cols)
    lim = b"".join(DP.BIDIR_LIMIT.pack(m, d, mhz) for m, d, mhz in limits)
    return [DP.tlv(0x10, meta), DP.tlv(0x11, rp), DP.tlv(0x12, cp), DP.tlv(0x13, lim)]


def _tlv_pair(item):
    """Accept either (tag, value) or already-serialized wire TLV bytes (tag, len, value)."""
    if isinstance(item, tuple):
        assert len(item) == 2, item
        return item
    raw = bytes(item)
    assert len(raw) >= 2 and len(raw) == 2 + raw[1], raw
    return (raw[0], raw[2:])


def build_info(*, minor=1, role=1, model=1, uid=UID_A, boot=123, rows=12, cols=12, fmt=1, map_id=1,
               max_acq=520833, max_port=520833, caps=7, tlvs=()):
    pairs = tuple(_tlv_pair(t) for t in tlvs)
    return DP.pack_info_payload(minor=minor, role=role, model=model, uid=uid, boot=boot, rows=rows, cols=cols,
                                fmt=fmt, map_id=map_id, max_acq=max_acq, max_port=max_port, caps=caps, tlvs=pairs)


def info_frame_hex(payload):
    frame = DP.Frame(DP.INFO, 0, 1, 1000, payload)
    parsed = DP.parse_info(frame)  # structural validation by desktop parser
    return frame.pack().hex().upper(), parsed


L1_ROWS = list(range(12))
L1_COLS = list(range(12))
PINS_32_ROWS = list(range(0, 32))
PINS_32_COLS = list(range(32, 64))
PINS_24_ROWS = list(range(0, 24))
PINS_24_COLS = list(range(24, 64))

SCENARIOS = []


def add_scenario(name, *, transport="serial", mode=P2, direction=FWD, controllable=True, conflict="", readonly_reason="",
                 board_present=True, info_payload=None, web_override=None, parity=True):
    global_info = None
    frame_hex = None
    if info_payload is not None:
        frame_hex, parsed = info_frame_hex(info_payload)
        global_info = parsed
    evaluations = []
    python_evaluations = []
    for single in (False, True):
        cap = RC.evaluate_capability(info=global_info, board_present=board_present, controllable=controllable,
                                     conflict=conflict, readonly_reason=readonly_reason, mode=mode,
                                     direction=direction, single=single)
        py = {
            "ok": bool(cap.ok), "continuous_ok": bool(cap.continuous_ok), "single_ok": bool(cap.single_ok),
            "rate_required": bool(cap.rate_required), "status": cap.status, "limit_mhz": int(cap.limit_mhz),
            "limit_source": cap.limit_source, "mode_limit_mhz": int(cap.mode_limit_mhz),
            "bidir_limit_mhz": (None if cap.bidir_limit_mhz is None else int(cap.bidir_limit_mhz)),
        }
        if web_override is not None:
            exp = dict(py)
            exp.update(web_override)
            blocked = {
                "no_board", "no_handshake", "conflict", "readonly", "not_controllable",
                "unregistered_model", "unregistered_configuration", "sim_spoofed",
                "invalid_mode_table", "invalid_bidir", "continuous_disabled",
                "single_unsupported", "zero_limit", "mode_unsupported", "direction_unsupported",
            }
            # A denied web capability never exposes a limit or permission; explicit override keys win.
            if web_override.get("status") in blocked:
                exp.update({"ok": False, "continuous_ok": False, "single_ok": False,
                            "limit_mhz": 0, "limit_source": "", "mode_limit_mhz": 0,
                            "bidir_limit_mhz": None})
                for key in ("ok", "continuous_ok", "single_ok", "limit_mhz", "limit_source",
                            "mode_limit_mhz", "bidir_limit_mhz"):
                    if key in web_override:
                        exp[key] = web_override[key]
            exp["rate_required"] = not single
        else:
            exp = dict(py)
        requests = []
        mhz_list = [0, 1, 10000, 10001, 123456, 500000, 520833, 520834, 1000000, -5, 4294967296] if not single else [0, 123456]
        for mhz in mhz_list:
            if single:
                if exp["single_ok"]:
                    req_exp = {"ok": True, "code": "single_ignored", "effective_mhz": 0}
                else:
                    code = exp["status"] if exp["status"] not in ("ok", "zero_limit", "continuous_disabled") else "single_unsupported"
                    req_exp = {"ok": False, "code": code, "effective_mhz": 0}
                req_py = req_exp
            else:
                if not exp["continuous_ok"]:
                    req_exp = {"ok": False, "code": exp["status"], "effective_mhz": 0}
                elif mhz < 0:
                    req_exp = {"ok": False, "code": "negative", "effective_mhz": 0}
                elif mhz == 0:
                    req_exp = {"ok": False, "code": "zero", "effective_mhz": 0}
                elif mhz > 0xFFFFFFFF:
                    req_exp = {"ok": False, "code": "out_of_range", "effective_mhz": 0}
                elif mhz > exp["limit_mhz"]:
                    req_exp = {"ok": False, "code": "over_limit", "effective_mhz": 0}
                else:
                    req_exp = {"ok": True, "code": "ok", "effective_mhz": mhz}
                req_py = req_exp
            requests.append({"mhz": mhz, "single": single, "expected": req_exp})
        evaluations.append({"single": single, "expected": exp, "requests": requests})
        python_evaluations.append({"single": single, "expected": py})
        if parity and web_override is None:
            # Cross-check the deterministic helper above against desktop validate_rate_request.
            for mhz, req in zip(mhz_list, requests):
                val = RC.validate_rate_request(mhz, cap, single=single)
                assert bool(val.ok) == req["expected"]["ok"], (name, single, mhz, val.code, req["expected"])
                assert val.code == req["expected"]["code"], (name, single, mhz, val.code, req["expected"])
                assert int(val.effective_mhz) == req["expected"]["effective_mhz"], (name, single, mhz, val.code, req["expected"])
    SCENARIOS.append({
        "name": name, "transport": transport, "mode": mode, "direction": direction,
        "controllable": controllable, "conflict": conflict, "readonly_reason": readonly_reason,
        "board_present": board_present, "infoFrameHex": frame_hex,
        "parity": bool(parity and web_override is None), "webOverride": web_override,
        "evaluations": evaluations, "pythonEvaluations": python_evaluations,
    })


# Registered real L1 (V1-mini): USB1 500 Hz, USB2 10 Hz, mode table + versions + temp.
add_scenario("l1_real_usb1", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"),
                                           mode_tlv([(1, 500000), (2, 500000)]), DP.tlv(0x20, bytes.fromhex("010101e803"))]))
add_scenario("l1_real_usb1_single", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(1, 500000), (2, 500000)])]))
add_scenario("l1_real_usb1_mode_b", transport="serial", mode=1, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(1, 500000), (2, 500000)])]))
add_scenario("l1_real_usb1_rev_denied", transport="serial", mode=P2, direction=REV,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(1, 500000), (2, 500000)])]))
add_scenario("l1_real_usb2", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=2, model=1, uid=UID_A, max_acq=500000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(1, 10000), (2, 10000)])]))
add_scenario("l1_real_u32_max_request", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=0xFFFFFFFF, max_port=0xFFFFFFFF, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(2, 0xFFFFFFFF)])]))

# Legacy V1.0 L1 (no version/mode/temp TLVs): only P2 is open.
add_scenario("l1_legacy_usb1", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=0, role=1, model=1, uid=UID_A, max_acq=520833, max_port=520833, caps=7,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")]))
add_scenario("l1_legacy_usb1_mode_b", transport="serial", mode=1, direction=FWD,
             info_payload=build_info(minor=0, role=1, model=1, uid=UID_A, max_acq=520833, max_port=520833, caps=7,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")]))
add_scenario("l1_legacy_usb2", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=0, role=2, model=1, uid=UID_A, max_acq=520833, max_port=10000, caps=3))

# Simulated L1: model=1, role 1/2, announced 520833 / 10000, no mode table -> legacy P2.
add_scenario("sim_l1_usb1", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_SIM_L1, max_acq=520833, max_port=520833, caps=7, tlvs=[
                 DP.tlv(0x90, b"\xaa\xbb"), DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), TEMP_L1]))
add_scenario("sim_l1_usb2", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=2, model=1, uid=UID_SIM_L1, max_acq=520833, max_port=10000, caps=3, tlvs=[
                 DP.tlv(0x90, b"\xaa\xbb"), DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), TEMP_L1]))

# Dynamic limits from mode table / max_acq / max_port / caps.
add_scenario("l1_mode_table_zero", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(1, 500000), (2, 0)])]))
add_scenario("l1_max_acq_zero", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=0, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(2, 500000)])]))
add_scenario("l1_max_port_zero", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=0, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(2, 500000)])]))
add_scenario("l1_caps_continuous_only", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=2,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(2, 500000)])]))
add_scenario("l1_caps_single_only", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=1,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(2, 500000)])]))
add_scenario("l1_fast_f_announced", transport="serial", mode=3, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(1, 500000), (2, 500000), (3, 100000)])]))
add_scenario("l1_mode_b_not_announced", transport="serial", mode=1, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(2, 500000)])]))

# Bidirectional SIM board (model 0xFF01) driven by INFO TLVs 0x10..0x13.
BIDIR_LIMITS_10HZ = [(P2, FWD, 10000), (P2, REV, 10000)]
add_scenario("sim_bidir_32x32_fwd", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, BIDIR_LIMITS_10HZ)))
add_scenario("sim_bidir_32x32_rev", transport="sim", mode=P2, direction=REV,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, BIDIR_LIMITS_10HZ)))
add_scenario("sim_bidir_32x32_mode_b", transport="sim", mode=1, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, BIDIR_LIMITS_10HZ)))
add_scenario("sim_bidir_32x32_dir3", transport="sim", mode=P2, direction=3,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, BIDIR_LIMITS_10HZ)))
add_scenario("sim_bidir_24x40_fwd", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=24, cols=40, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_24_ROWS, PINS_24_COLS, 64, BIDIR_LIMITS_10HZ)))
add_scenario("sim_bidir_limit_zero", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, [(P2, FWD, 0), (P2, REV, 10000)])))
add_scenario("sim_bidir_caps_single_only", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=1,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, BIDIR_LIMITS_10HZ)))
add_scenario("sim_bidir_no_extension", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3))

# Conflict / read-only / handshake state scenarios.
L1_BASE_PAYLOAD = build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=500000, max_port=500000, caps=7,
                             tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(1, 500000), (2, 500000)])])
add_scenario("l1_conflict", transport="serial", mode=P2, direction=FWD, conflict="other_port", info_payload=L1_BASE_PAYLOAD)
add_scenario("l1_readonly", transport="serial", mode=P2, direction=FWD, readonly_reason="not_owner", info_payload=L1_BASE_PAYLOAD)
add_scenario("l1_not_controllable", transport="serial", mode=P2, direction=FWD, controllable=False, info_payload=L1_BASE_PAYLOAD)
add_scenario("l1_no_handshake", transport="serial", mode=P2, direction=FWD, info_payload=None)
add_scenario("l1_no_board", transport="serial", mode=P2, direction=FWD, board_present=False, info_payload=None)

# Web-only stricter/security divergences (documented in 验收/第01轮/research/protocol.md).
add_scenario("sim_model_on_serial", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, BIDIR_LIMITS_10HZ)),
             web_override={"status": "sim_spoofed"}, parity=False)
add_scenario("unknown_model_2", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=0, role=1, model=2, uid=UID_A, rows=32, cols=32, max_acq=10000, max_port=10000, caps=3),
             web_override={"status": "unregistered_model"}, parity=False)
add_scenario("l1_unregistered_geometry", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, rows=10, cols=10, max_acq=500000, max_port=500000, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), mode_tlv([(2, 500000)])]),
             web_override={"status": "unregistered_configuration"}, parity=False)
add_scenario("empty_mode_table", transport="serial", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=1, uid=UID_A, max_acq=520833, max_port=520833, caps=7,
                                     tlvs=[DP.tlv(1, b"1.2.0"), DP.tlv(2, b"V1-mini"), DP.tlv(3, b""), TEMP_L1]),
             web_override={"status": "mode_unsupported"}, parity=False)
add_scenario("sim_bidir_malformed", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb"), DP.tlv(0x10, DP.BIDIR_META.pack(1, 3, 64, 11, 7))]),
             web_override={"status": "invalid_bidir"}, parity=False)
add_scenario("bidir_with_mode_table", transport="sim", mode=P2, direction=FWD,
             info_payload=build_info(minor=1, role=1, model=0xFF01, uid=UID_BIDIR_64, boot=123, rows=32, cols=32, fmt=1, map_id=9,
                                     max_acq=10000, max_port=10000, caps=3,
                                     tlvs=[DP.tlv(0x90, b"\xaa\xbb")] + bidir_tlvs(PINS_32_ROWS, PINS_32_COLS, 64, BIDIR_LIMITS_10HZ)
                                           + [mode_tlv([(2, 8000)])]),
             web_override={"ok": True, "continuous_ok": True, "single_ok": True, "rate_required": False,
                           "status": "ok", "limit_mhz": 8000, "limit_source": "mode",
                           "mode_limit_mhz": 8000, "bidir_limit_mhz": 10000}, parity=False)

caps_vectors = {
    "generatedBy": "tests/fixtures/protocol/generate_python_truth.py",
    "sources": {
        "desktopRateConfig": {"path": "01_通用上位机/源码/arrayreader/rate_config.py", "sha256": sha256_file(DESKTOP_SRC / "arrayreader" / "rate_config.py")},
        "desktopProtocol": {"path": "01_通用上位机/源码/arrayreader/protocol.py", "sha256": sha256_file(DESKTOP_SRC / "arrayreader" / "protocol.py")},
    },
    "note": "expected = web expectation (Python parity unless parity=false, where webOverride records the intentional stricter/security difference); pythonEvaluations = raw desktop behavior.",
    "scenarios": SCENARIOS,
}
write_json("caps_vectors.json", caps_vectors)
print("capability scenarios written:", len(SCENARIOS))

# --------------------------------------------------------------------------- #
# 6. Manifest | ZH: 清单（含 SHA-256）
# --------------------------------------------------------------------------- #
manifest = {
    "generatedBy": "tests/fixtures/protocol/generate_python_truth.py",
    "platformRoot": str(PLATFORM),
    "sources": {
        "desktopProtocol": sha256_file(DESKTOP_SRC / "arrayreader" / "protocol.py"),
        "desktopR16": sha256_file(DESKTOP_SRC / "arrayreader" / "r16.py"),
        "desktopRateConfig": sha256_file(DESKTOP_SRC / "arrayreader" / "rate_config.py"),
        "sharedProtocolV1": sha256_file(EXAMPLES / "protocol_v1.py"),
        "sharedResistance16": sha256_file(EXAMPLES / "resistance16.py"),
        "matrix_306.bin": sha256_file(EXAMPLES / "matrix_306.bin"),
        "dialogue.bin": sha256_file(EXAMPLES / "dialogue.bin"),
        "sim_2x3_both.bin": sha256_file(EXAMPLES / "sim_2x3_both.bin"),
        "sim_24x40_both.bin": sha256_file(EXAMPLES / "sim_24x40_both.bin"),
    },
    "files": {},
}
for item in sorted(HERE.iterdir()):
    if item.is_file() and item.name != "fixture_manifest.json":
        manifest["files"][item.name] = {"bytes": item.stat().st_size, "sha256": hashlib.sha256(item.read_bytes()).hexdigest()}
write_json("fixture_manifest.json", manifest)
print("manifest written; fixtures complete")
