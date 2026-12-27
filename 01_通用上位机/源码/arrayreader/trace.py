"ZH: 仅由正式编码器构建的规范主机->板跟踪向量。\n\n这些字节用于离线切换/与固件交叉检查\n代理。  它们永远不会被该模块写入物理端口。  隔离\n超限请求被标记并且只能发送到模拟固件\n正在测试中。\n\nEN: Canonical host->board trace vectors built only by the formal encoders.\n\nThese bytes are for offline hand-over / cross checking with the firmware\nagent.  They are never written to a physical port by this module.  Isolated\nover-limit requests are tagged and must only be sent to a simulated firmware\nunder test."
from __future__ import annotations
from .i18n import tr as _tr

import json
from pathlib import Path

from . import protocol as P

L1_BOOT = 123
L1_SID = 9       # the documented test-mode session id (dialogue.bin uses 9) | ZH: 记录的测试模式会话 ID（dialogue.bin 使用 9）


def _entry(case, role, frame: P.Frame, **extra):
    d = {"case": case, "role": role, "direction": "host_to_board",
         "hex": frame.pack().hex().upper()}
    d.update(extra)
    return d


def host_trace_entries():
    "ZH: 来自正式编码器的规范请求（L1 的 boot=123，sid=9）。\n\nEN: Canonical requests from the formal encoders (boot=123, sid=9 for L1)."
    e = []
    e.append(_entry("info_usb1", 1, P.encode_get_info(1),
                    note=_tr("msg.9d98f9192ebd")))
    e.append(_entry("info_uart", 2, P.encode_get_info(1),
                    note=_tr("msg.1b27c7af9233")))
    e.append(_entry("get_temp_usb1", 1, P.encode_get_temp(42),
                    note=_tr("msg.ff025c4c6941")))
    e.append(_entry("get_temp_uart", 2, P.encode_get_temp(42)))
    e.append(_entry("start_usb1_p2_500hz", 1,
                    P.encode_start(2, L1_BOOT, P.MODE_P2, False, 1, 500000),
                    expect=_tr("msg.a41285cfbf17")))
    e.append(_entry("ping_usb1_sid9", 1, P.encode_ping(3, L1_SID),
                    expect=_tr("msg.28ddd0f86d8f")))
    e.append(_entry("status_usb1", 1, P.encode_get_status(4),
                    expect="STATUS: owner=1, mode=2, state=1"))
    e.append(_entry("stop_usb1_sid9", 1, P.encode_stop(5, L1_SID),
                    expect=_tr("msg.eea9b1ebde91")))
    e.append(_entry("start_usb1_single", 1,
                    P.encode_start(6, L1_BOOT, P.MODE_P2, True, 1, 0),
                    expect=_tr("msg.cfe7a66b7323")))
    e.append(_entry("start_usb1_1khz_over_limit", 1,
                    P.encode_start(7, L1_BOOT, P.MODE_P2, False, 1, 1000000),
                    isolated=True,
                    note=_tr("msg.ae3e6d268230")))
    e.append(_entry("uart_start_p2_500hz_over_limit", 2,
                    P.encode_start(2, L1_BOOT, P.MODE_P2, False, 1, 500000),
                    isolated=True,
                    note=_tr("msg.75674bc72867")))
    e.append(_entry("uart_start_p2_10hz_legal", 2,
                    P.encode_start(3, L1_BOOT, P.MODE_P2, False, 1, 10000),
                    expect=_tr("msg.b45751193c0b")))
    # Draft bidirectional simulation samples (model 0xFF01 only): 24x40 fixture sequence | ZH: 草稿双向仿真样本（仅限型号 0xFF01）：24x40 夹具序列
    e.append(_entry("sim24x40_info_fwd", 1, P.encode_get_info(1),
                    device="SIM 24x40 (model 0xFF01, boot=123)",
                    expect="INFO: minor=1, bidir TLVs 0x10-0x13, 24x40, map_id=9, profile 11 rev 7"))
    e.append(_entry("sim24x40_start_dir_fwd", 1,
                    P.encode_start_dir(2, L1_BOOT, P.MODE_P2, False, 1, 10000,
                                       9, 11, 7, 1),
                    device="SIM 24x40", expect=_tr("msg.6ff35b07fb81")))
    e.append(_entry("sim24x40_info_rev", 1, P.encode_get_info(3), device="SIM 24x40"))
    e.append(_entry("sim24x40_start_dir_rev", 1,
                    P.encode_start_dir(4, L1_BOOT, P.MODE_P2, False, 1, 10000,
                                       9, 11, 7, 2),
                    device="SIM 24x40", expect=_tr("msg.1099b16bdbd0")))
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
    "ZH: 结构验证：每个十六进制恰好是一个 CRC 有效的主机帧。\n\nEN: Structural validation: every hex is exactly one CRC-valid host frame."
    entries = read_trace(path)
    for d in entries:
        fr = d["_frame"]
        if d["direction"] == "host_to_board" and fr.kind not in (1, 2, 3, 4, 5, 6, 7):
            raise AssertionError("host trace has unexpected kind")
        if d["role"] not in (1, 2):
            raise AssertionError("role must be 1 or 2")
    return len(entries)
