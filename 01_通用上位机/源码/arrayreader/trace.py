"""Canonical host->board trace vectors built only by the formal encoders.

These bytes are for offline hand-over / cross checking with the firmware
agent.  They are never written to a physical port by this module.  Isolated
over-limit requests are tagged and must only be sent to a simulated firmware
under test.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import protocol as P

L1_BOOT = 123
L1_SID = 9       # the documented test-mode session id (dialogue.bin uses 9)


def _entry(case, role, frame: P.Frame, **extra):
    d = {"case": case, "role": role, "direction": "host_to_board",
         "hex": frame.pack().hex().upper()}
    d.update(extra)
    return d


def host_trace_entries():
    """Canonical requests from the formal encoders (boot=123, sid=9 for L1)."""
    e = []
    e.append(_entry("info_usb1", 1, P.encode_get_info(1),
                    note="GET_INFO, seq=1, sid=0; expected INFO 12x12 / 1.2.0 / V1-mini / 温度源"))
    e.append(_entry("info_uart", 2, P.encode_get_info(1),
                    note="同一板 USB2 应答 role=2；版本与 USB1 一致"))
    e.append(_entry("get_temp_usb1", 1, P.encode_get_temp(42),
                    note="GET_TEMP seq=42, sid=0；期望 TEMP 42.30 °C, sample 985000 us"))
    e.append(_entry("get_temp_uart", 2, P.encode_get_temp(42)))
    e.append(_entry("start_usb1_p2_500hz", 1,
                    P.encode_start(2, L1_BOOT, P.MODE_P2, False, 1, 500000),
                    expect="ACK OK, sid=9, actual=500000 mHz; 随后 306 B DATA"))
    e.append(_entry("ping_usb1_sid9", 1, P.encode_ping(3, L1_SID),
                    expect="ACK OK，续期 500 ms 心跳"))
    e.append(_entry("status_usb1", 1, P.encode_get_status(4),
                    expect="STATUS: owner=1, mode=2, state=1"))
    e.append(_entry("stop_usb1_sid9", 1, P.encode_stop(5, L1_SID),
                    expect="ACK OK，停机后 state=0 owner=0"))
    e.append(_entry("start_usb1_single", 1,
                    P.encode_start(6, L1_BOOT, P.MODE_P2, True, 1, 0),
                    expect="ACK OK，一帧 DATA 后自动空闲（若板为单次自动复位）"))
    e.append(_entry("start_usb1_1khz_over_limit", 1,
                    P.encode_start(7, L1_BOOT, P.MODE_P2, False, 1, 1000000),
                    isolated=True,
                    note="隔离限速测试：超过 max_acq=520833 mHz，期望 ACK RATE_LIMIT(3)；主机预检不会发送"))
    e.append(_entry("uart_start_p2_500hz_over_limit", 2,
                    P.encode_start(2, L1_BOOT, P.MODE_P2, False, 1, 500000),
                    isolated=True,
                    note="隔离的 UART 超限请求：UART 上限 10000 mHz，期望 ACK RATE_LIMIT(3)，不得送实物"))
    e.append(_entry("uart_start_p2_10hz_legal", 2,
                    P.encode_start(3, L1_BOOT, P.MODE_P2, False, 1, 10000),
                    expect="ACK OK，actual=10000 mHz，UART 合法低速"))
    # Draft bidirectional simulation samples (model 0xFF01 only): 24x40 fixture sequence
    e.append(_entry("sim24x40_info_fwd", 1, P.encode_get_info(1),
                    device="SIM 24x40 (model 0xFF01, boot=123)",
                    expect="INFO: minor=1, bidir TLVs 0x10-0x13, 24x40, map_id=9, profile 11 rev 7"))
    e.append(_entry("sim24x40_start_dir_fwd", 1,
                    P.encode_start_dir(2, L1_BOOT, P.MODE_P2, False, 1, 10000,
                                       9, 11, 7, 1),
                    device="SIM 24x40", expect="ACK OK sid=31, 反扫前 FWD DATA 逻辑 24x40"))
    e.append(_entry("sim24x40_info_rev", 1, P.encode_get_info(3), device="SIM 24x40"))
    e.append(_entry("sim24x40_start_dir_rev", 1,
                    P.encode_start_dir(4, L1_BOOT, P.MODE_P2, False, 1, 10000,
                                       9, 11, 7, 2),
                    device="SIM 24x40", expect="ACK OK sid=32, REV DATA 与 FWD 逻辑坐标一致"))
    e.append(_entry("sim24x40_ping_sid32", 1, P.encode_ping(5, 32), device="SIM 24x40"))
    e.append(_entry("sim24x40_stop_sid32", 1, P.encode_stop(6, 32), device="SIM 24x40"))
    return e


def write_trace(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = host_trace_entries()
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return len(entries)


def read_trace(path):
    out = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        blob = bytes.fromhex(d["hex"].replace(" ", ""))
        fr = P.unpack_frame(blob)
        d["_frame"] = fr
        out.append(d)
    return out


def verify_host_trace(path):
    """Structural validation: every hex is exactly one CRC-valid host frame."""
    entries = read_trace(path)
    for d in entries:
        fr = d["_frame"]
        if d["direction"] == "host_to_board" and fr.kind not in (1, 2, 3, 4, 5, 6, 7):
            raise AssertionError("host trace has unexpected kind")
        if d["role"] not in (1, 2):
            raise AssertionError("role must be 1 or 2")
    return len(entries)
