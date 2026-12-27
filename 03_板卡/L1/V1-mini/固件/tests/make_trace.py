"""ZH: 用共用协议参考编码器产生主机请求，驱动同源代码的 sim_board，录制 trace.jsonl。

用法（在固件目录）:
    python -B tests/make_trace.py --out ../../../../08_验证/待复验/双端01/firmware/trace.jsonl

sim_board.exe 由 build_host.py 生成。测试身份固定 boot=123、UID=0123456789ABCDEF12345678、
first_sid=9；生产固件不使用这些常量。
EN: Use the shared protocol reference encoder to produce host requests, drive the same-code
sim_board, and record trace.jsonl.

Usage (in the firmware directory):
    python -B tests/make_trace.py --out <path>/trace.jsonl

sim_board.exe is produced by build_host.py. Test-only identity is boot=123,
UID=0123456789ABCDEF12345678, first_sid=9; production firmware does not use these constants.
"""

from __future__ import annotations

import argparse
import json
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FW = HERE.parent
ROOT = FW.parents[3]          # ZH: 阵列读出平台。 EN: platform root.
EXAMPLES = ROOT / "02_通信与协议" / "examples"
if str(EXAMPLES) not in sys.path:
    sys.path.insert(0, str(EXAMPLES))

import protocol_v1 as P  # noqa: E402  # ZH: 共用参考编码器，只读。 EN: shared reference encoder, read-only.
import check_temperature as CT  # noqa: E402  # ZH: 共用温度/样例解码器。 EN: shared temperature/sample decoder.

UID = bytes.fromhex("0123456789ABCDEF12345678")
BOOT = 123
GET_TEMP, TEMP = 0x07, 0x87


class Sim:
    def __init__(self, exe: Path):
        self.p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  errors="replace", bufsize=1)
        hello = self.p.stdout.readline().strip()
        if hello != "READY":
            raise RuntimeError("sim_board did not start: " + repr(hello) + self.p.stderr.read())

    def cmd(self, line: str):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        out = []
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                raise RuntimeError("sim_board closed: " + self.p.stderr.read())
            ln = ln.rstrip("\r\n")
            if ln == "END":
                break
            out.append(ln)
        return out

    def close(self):
        try:
            self.cmd("QUIT")
        except Exception:
            pass
        self.p.wait(timeout=5)


class Recorder:
    def __init__(self, sim: Sim):
        self.sim = sim
        self.rows: list[dict] = []
        self.events: list[str] = []

    def _tx(self, case, lines, expect=None):
        got = []
        for ln in lines:
            if ln.startswith("TX "):
                parts = ln.split()
                role, isdata, length, hx = int(parts[1]), int(parts[2]), int(parts[3]), parts[4]
                if len(hx) != 2 * length:
                    raise AssertionError("TX length mismatch " + ln[:80])
                self.rows.append({"case": case, "role": role,
                                  "direction": "board_to_host", "hex": hx})
                got.append((role, isdata, bytes.fromhex(hx)))
            else:
                self.events.append(ln)
        if expect is not None and expect != len(got):
            raise AssertionError("%s: expected %d replies, got %d: %s" % (case, expect, len(got), lines))
        return got

    def rx(self, case, role, data: bytes, now: int, expect_replies: int | None = None):
        hx = data.hex().upper()
        self.rows.append({"case": case, "role": role, "direction": "host_to_board", "hex": hx})
        lines = self.sim.cmd("RX %d %d %s" % (role, now, hx))
        return self._tx(case, lines, expect_replies)

    def slot(self, case, now: int, frame_us: int, codes_or_bytes, valid=True,
             expect_replies: int = 1):
        if valid:
            if isinstance(codes_or_bytes, (bytes, bytearray)):
                payload = bytes(codes_or_bytes)
            else:
                payload = struct.pack("<144H", *codes_or_bytes)
            assert len(payload) == 288
            lines = self.sim.cmd("SLOT 1 %d %d %s" % (frame_us, now, payload.hex()))
        else:
            lines = self.sim.cmd("SLOT 0 %d %d" % (frame_us, now))
        return self._tx(case, lines, expect_replies)

    def plain(self, line: str):
        return self.sim.cmd(line)


def req_get_info(seq):
    return P.Frame(P.GET_INFO, 0, seq, 0).pack()


def req_get_status(seq):
    return P.Frame(P.GET_STATUS, 0, seq, 0).pack()


def req_get_temp(seq):
    return P.Frame(GET_TEMP, 0, seq, 0).pack()


def req_start(seq, boot=BOOT, mode=2, single=0, fmt=1, mhz=0):
    return P.Frame(P.START_REQ, 0, seq, 0,
                   P.START.pack(boot, mode, single, fmt, mhz)).pack()


def req_ping(sid, seq):
    return P.Frame(P.PING, sid, seq, 0).pack()


def req_stop(sid, seq):
    return P.Frame(P.STOP, sid, seq, 0).pack()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", default=str(FW / "build" / "sim_board.exe"))
    ap.add_argument("--out", default=str(ROOT / "08_验证" / "待复验" / "双端01" / "firmware" / "trace.jsonl"))
    args = ap.parse_args()

    matrix = (EXAMPLES / "matrix_306.bin").read_bytes()
    assert len(matrix) == 306 and matrix[3] == P.DATA
    matrix_payload = matrix[16:304]
    matrix_codes = struct.unpack("<144H", matrix_payload)

    sim = Sim(Path(args.sim))
    r = Recorder(sim)
    r.plain("INIT %d 9 %s" % (BOOT, UID.hex()))
    ev = r.plain("SNAP")
    assert ev[0].startswith("SNAP state=0 owner=0")

    # ZH: INFO——两个物理口各自返回 role/max_port/caps，同 UID/boot/版本。
    # EN: INFO - each physical port returns role/max_port/caps; same UID/boot/version.
    r.rx("info_usb", 1, req_get_info(1), 0, 1)
    r.rx("info_uart", 2, req_get_info(1), 0, 1)

    # ZH: 温度——先初始化态；再给定测试样本，seq=42 的 TEMP 与文档样例逐字节一致。
    # EN: Temperature - initial state first; then the documented sample, TEMP seq 42 bytes exact.
    r.rx("get_temp_init", 1, req_get_temp(41), 1000, 1)
    r.plain("TEMP 0 4230 985000")

    # ZH: 单次 P2，boot=123，首个分配 sid=9；DATA 与 matrix_306.bin 逐字节一致。
    # EN: single P2, boot=123, first allocated sid=9; DATA equals matrix_306.bin byte for byte.
    r.rx("start_single_p2", 1, req_start(2, single=1), 20000, 1)
    r.slot("data_single_p2", 31000, 31000, matrix_payload)
    r.plain("TXDONE 1 1")
    r.plain("SNAP")

    r.rx("get_temp_valid", 1, req_get_temp(42), 1000000, 1)

    # ZH: USB1 连续 P2 500 Hz——新 sid=10；第二口 BUSY；错 owner 的 STOP 被拒。
    # EN: USB1 continuous P2 500 Hz - new sid=10; second port BUSY; wrong-owner STOP is rejected.
    r.rx("start_usb_500hz", 1, req_start(3, mode=2, mhz=500000), 1100000, 1)
    r.rx("start_uart_busy", 2, req_start(2, mode=2, mhz=500000), 1100000, 1)
    r.rx("stop_wrong_owner", 2, req_stop(10, 3), 1100000, 1)
    r.rx("ping_usb", 1, req_ping(10, 4), 1300000, 1)
    r.slot("data_cont_usb_0", 1320000, 1101000, matrix_codes)
    r.slot("data_cont_usb_1", 1320000, 1103000, matrix_codes)
    r.slot("data_cont_usb_2", 1320000, 1105000, matrix_codes)
    r.plain("TXDONE 1 3")
    r.rx("status_usb_cont", 1, req_get_status(5), 1500000, 1)
    r.rx("ping_usb_renew", 1, req_ping(10, 6), 1800000, 1)
    r.rx("get_temp_during_cont", 1, req_get_temp(7), 1810000, 1)
    r.rx("get_temp_uart_during_cont", 2, req_get_temp(4), 1810000, 1)
    r.rx("stop_usb", 1, req_stop(10, 8), 2000000, 1)
    r.rx("status_after_stop", 1, req_get_status(9), 2000000, 1)
    # ZH: 旧 START 重试（相同 seq/内容）只能重放旧 ACK，不得复活采集。
    # EN: A retried old START (same seq/content) may only replay the old ACK, never revive acquisition.
    r.rx("old_start_retry_after_stop", 1, req_start(3, mode=2, mhz=500000), 2001000, 1)
    r.rx("status_still_idle", 1, req_get_status(10), 2001000, 1)

    # ZH: UART 超限（20 Hz > 10 Hz）-> RATE_LIMIT；10 Hz 可接受，实际值 10000 mHz。
    # EN: UART over limit (20 Hz > 10 Hz) -> RATE_LIMIT; 10 Hz accepted with actual 10000 mHz.
    r.rx("uart_rate_limit", 2, req_start(5, mode=2, mhz=20000), 2100000, 1)
    r.rx("start_uart_10hz", 2, req_start(6, mode=2, mhz=10000), 2100000, 1)
    r.rx("ping_uart", 2, req_ping(11, 7), 2150000, 1)
    r.slot("data_cont_uart", 2160000, 2101000, matrix_codes)
    r.plain("TXDONE 1 1")
    r.rx("stop_uart", 2, req_stop(11, 8), 2500000, 1)
    r.rx("start_uart_single", 2, req_start(9, single=1), 2501000, 1)
    r.slot("data_single_uart", 2600000, 2601000, matrix_codes)
    r.plain("TXDONE 1 1")
    r.rx("start_bad_boot", 2, req_start(10, boot=124, single=1), 2700000, 1)
    r.rx("start_mode_f_closed", 2, req_start(11, mode=3, single=0, mhz=500000), 2700000, 1)

    # ZH: USB 掉线/恢复——LINK down 迫使 owner 停机，fault=3，必须重新 START。
    # EN: USB link loss/recovery - LINK down faults the owner (fault=3); a fresh START is required.
    r.rx("start_usb_before_linkloss", 1, req_start(11, mode=2, mhz=500000), 2800000, 1)
    r.plain("LINK 1 0 2800100")
    r.rx("status_after_linkloss", 2, req_get_status(12), 2800100, 1)
    r.plain("LINK 1 1 2810000")
    r.rx("status_after_linkup", 2, req_get_status(13), 2810000, 1)
    r.rx("restart_usb_after_linkup", 1, req_start(12, mode=2, mhz=500000), 2820000, 1)

    # ZH: 2 s 心跳超时——fault=2、owner 释放；下一成功 START 清 fault。
    # EN: 2 s heartbeat timeout - fault=2, owner released; next successful START clears fault.
    r.plain("TICK 4820000")
    r.rx("status_after_heartbeat_timeout", 2, req_get_status(14), 4820100, 1)
    r.rx("start_single_after_timeout", 1, req_start(13, single=1), 4900000, 1)
    r.slot("data_single_after_timeout", 4910000, 4900500, matrix_codes)
    r.plain("TXDONE 1 1")

    s = r.plain("SNAP")
    print(s[0])

    sim.close()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        for row in r.rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("wrote", out, len(r.rows), "frames")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
