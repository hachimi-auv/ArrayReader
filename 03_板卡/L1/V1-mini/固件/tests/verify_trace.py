"""ZH: 独立验证 trace.jsonl：只用共用参考解析器（不调用固件代码）核对字节与语义。
EN: Independently validate trace.jsonl: check bytes and semantics with only the shared
reference parsers (no firmware code).
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FW = HERE.parent
ROOT = FW.parents[3]
EXAMPLES = ROOT / "02_通信与协议" / "examples"
if str(EXAMPLES) not in sys.path:
    sys.path.insert(0, str(EXAMPLES))

import protocol_v1 as P  # noqa: E402  # ZH: 共用参考解析器。 EN: shared reference parser.
_V = json.loads((FW / "version.json").read_text(encoding="utf-8"))
_APPVER, _HWREV = _V["app_version"], _V["hardware_revision"]
import check_temperature as CT  # noqa: E402  # ZH: 共用温度解码。 EN: shared temperature decoder.
import resistance16 as R16  # noqa: E402  # ZH: 共用 R16 参考。 EN: shared R16 reference.

GET_TEMP, TEMP = 0x07, 0x87
CASE_ACK = {
    "start_single_p2": (0, 0, 9),
    "start_usb_500hz": (0, 500000, 10),
    "start_uart_busy": (1, 0, 0),
    "stop_wrong_owner": (2, 0, 10),
    "ping_usb": (0, 0, 10),
    "ping_usb_renew": (0, 0, 10),
    "stop_usb": (0, 0, 10),
    "old_start_retry_after_stop": (0, 500000, 10),
    "uart_rate_limit": (3, 0, 0),
    "start_uart_10hz": (0, 10000, 11),
    "ping_uart": (0, 0, 11),
    "stop_uart": (0, 0, 11),
    "start_uart_single": (0, 0, 12),
    "start_bad_boot": (2, 0, 0),
    "start_mode_f_closed": (4, 0, 0),
    "start_usb_before_linkloss": (0, 500000, 13),
    "restart_usb_after_linkup": (0, 500000, 14),
    "start_single_after_timeout": (0, 0, 15),
}
CASE_DATA = ["data_single_p2", "data_cont_usb_0", "data_cont_usb_1", "data_cont_usb_2",
             "data_cont_uart", "data_single_uart", "data_single_after_timeout"]


def fail(msg):
    raise AssertionError(msg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trace", default=str(ROOT / "08_验证" / "待复验" / "双端01" / "firmware" / "trace.jsonl"))
    args = ap.parse_args()
    path = Path(args.trace)
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(x) for x in raw_lines if x.strip()]
    nfail = 0

    def ok(cond, msg):
        nonlocal nfail
        if not cond:
            nfail += 1
            print("FAIL:", msg)

    # ZH: 每行必须有文档规定的四个键；direction/role 取值合法。
    # EN: every line must have the four documented keys; direction/role domain valid.
    for i, rr in enumerate(rows):
        ok(set(rr) == {"case", "role", "direction", "hex"}, "line %d keys" % (i + 1))
        ok(rr["role"] in (1, 2), "line %d role" % (i + 1))
        ok(rr["direction"] in ("host_to_board", "board_to_host"), "line %d direction" % (i + 1))
        try:
            bytes.fromhex(rr["hex"])
        except ValueError:
            ok(False, "line %d hex" % (i + 1))

    frames = {}
    for i, rr in enumerate(rows):
        blob = bytes.fromhex(rr["hex"])
        s = P.Stream()
        s.data_len = 288
        ff = s.feed(blob)
        ok(len(ff) == 1 and len(s.buf) == 0, "line %d one complete frame" % (i + 1))
        if rr["direction"] == "board_to_host":
            frames.setdefault(rr["case"], []).append((rr, ff[0]))

    # ZH: 两口的 INFO，经官方 read_info 解析。
    # EN: INFO from the two ports via the official read_info.
    info = {}
    for case_, role in (("info_usb", 1), ("info_uart", 2)):
        outs = frames.get(case_, [])
        ok(len(outs) == 1 and outs[0][0]["direction"] == "board_to_host", case_ + " INFO present")
        f = outs[0][1]
        ok(f.kind == P.INFO_R and f.sid == 0 and f.seq == 1, case_ + " INFO header")
        d = P.read_info(f)
        info[role] = d
        ok(d["role"] == role and d["minor"] == 1 and d["model"] == 1, case_ + " role/minor/model")
        ok(d["rows"] == 12 and d["cols"] == 12 and d["fmt"] == 1 and d["map_id"] == 1, case_ + " geometry")
        ok(d["uid"] == bytes.fromhex("0123456789ABCDEF12345678") and d["boot"] == 123, case_ + " identity")
        ok(CT.semantic_fields(d) == (_APPVER, _HWREV), case_ + " versions")
        ok(CT.sources(d) == {1: (1, 1000)}, case_ + " temperature descriptor")
        ok(any(t == 3 for t, _ in d["tlv"]), case_ + " mode table")
        if role == 1:
            ok(d["max_port"] == 500000 and d["caps"] == 7 and d["max_acq"] == 500000, "USB caps")
            ok(d["uid"] == info[2]["uid"] if 2 in info else True, "same uid")
        else:
            ok(d["max_port"] == 10000 and d["caps"] == 3 and d["max_acq"] == 500000, "UART caps")
            ok(d["uid"] == info[1]["uid"] and d["boot"] == info[1]["boot"], "same board identity")
    ok(len(frames["info_usb"]) == 1 and len(frames["info_uart"]) == 1, "one INFO each")

    # ZH: 模式表检查：两角色只公告 B 和 P2（无 F），且每条目 ≤ max_port。
    # EN: mode table check: both roles announce B and P2 only (no F), each bounded by max_port.
    for role in (1, 2):
        mt = dict((t, v) for t, v in info[role]["tlv"] if t == 3)[3]
        entries = dict(struct.iter_unpack("<BI", mt))
        ok(set(entries) == {1, 2}, "mode table has B+P2 only")
        ok(all(v <= info[role]["max_port"] for v in entries.values()), "mode table <= max_port")
        if role == 1:
            ok(entries == {1: 500000, 2: 500000}, "USB mode table")

    # ZH: TEMP 文档逐字节样例。
    # EN: TEMP byte-exact documented vector.
    outs = frames["get_temp_init"]
    ok(len(outs) == 1 and outs[0][1].kind == TEMP and outs[0][1].seq == 41, "temp init response")
    ti = CT.decode(outs[0][1], info[1], role=1, seq=41)
    ok(ti == {1: (1, None)}, "temperature status INIT before sample: %r" % (ti,))
    outs = frames["get_temp_valid"]
    ok(len(outs) == 1, "temp valid present")
    f = outs[0][1]
    ok(f.payload == bytes.fromhex("7B000000" "01" "01" "00" "8610" "A8070F00"), "TEMP payload exact")
    ok(f.us == 1000000 and f.seq == 42 and f.sid == 0, "TEMP t_us/seq/sid")
    ok(CT.decode(f, info[1], role=1, seq=42) == {1: (0, 4230)}, "TEMP decode 4230")
    doc_temp = "A55A01870D0000002A00000040420F007B0000000101008610A8070F007B33"
    ok(rows[[i for i, x in enumerate(rows) if x["case"] == "get_temp_valid" and x["direction"] == "board_to_host"][0]]["hex"].upper() == doc_temp, "documented TEMP vector byte-exact")
    for c in ("get_temp_during_cont", "get_temp_uart_during_cont"):
        got = CT.decode(frames[c][0][1], info[1] if c.endswith("cont") and "uart" not in c else info[2],
                        role=1 if "uart" not in c else 2, seq=frames[c][0][1].seq)
        ok(got == {1: (0, 4230)}, c + " valid 4230")

    # ZH: ACK 结果 / actual mHz / 帧头 sid。
    # EN: ACK result / actual mhz / header sid.
    for case_, (result, mhz, sid) in CASE_ACK.items():
        outs = frames.get(case_, [])
        ok(len(outs) == 1, case_ + " one ACK")
        if not outs:
            continue
        f = outs[0][1]
        ok(f.kind == P.ACK_R and len(f.payload) == 8, case_ + " ACK shape")
        orig, res, reserved, amhz = struct.unpack("<BBHI", f.payload)
        want_orig = (P.START_REQ if case_.startswith(("start", "old_start", "restart", "uart_rate")) else
                     (P.PING if case_.startswith("ping") else P.STOP))
        ok(orig == want_orig, case_ + " ACK original type")
        ok(res == result, "%s result %d != %d" % (case_, res, result))
        ok(reserved == 0, case_ + " reserved 0")
        ok(amhz == mhz, "%s actual %d != %d" % (case_, amhz, mhz))
        if result == 0 and (case_.startswith(("start_", "restart_", "old_start"))):
            ok(f.sid == sid, case_ + " header sid")
            ok(f.sid != 0, case_ + " nonzero sid")

    # ZH: DATA 帧。
    # EN: DATA frames.
    mat = (EXAMPLES / "matrix_306.bin").read_bytes()
    ok(frames["data_single_p2"][0][0]["hex"].upper() == mat.hex().upper(), "single DATA equals matrix_306.bin")
    seen_sids = {}
    for c in CASE_DATA:
        outs = frames.get(c, [])
        ok(len(outs) == 1, c + " one DATA")
        if not outs:
            continue
        f = outs[0][1]
        ok(f.kind == PROTO_DATA if False else f.kind == P.DATA, c + " type")
        ok(len(f.payload) == 288 and len(outs[0][0]["hex"]) == 612, c + " length 306B")
        codes = P.matrix_codes(f, info[outs[0][0]["role"]], f.sid)
        ok(len(codes) == 144, c + " 144 points")
        ok(codes[6:9] == (65533, 65534, 65535), "quality codes kept")
        ok(codes[3:6] == (61200, 63200, 65000), "R16 boundary codes")
        seen_sids.setdefault(f.sid, []).append(f.seq)
    ok(seen_sids.get(10) == [0, 1, 2], "cont USB seq 0,1,2: %r" % (seen_sids.get(10),))
    ok(seen_sids.get(11) == [0], "uart cont seq")
    ok(seen_sids.get(12) == [0], "uart single seq")
    ok(seen_sids.get(15) == [0], "single after timeout seq")
    ok(len(set(f.sid for c in CASE_DATA for f in [frames[c][0][1]])) == 5, "distinct session ids per capture")

    # ZH: STATUS 计数与状态机检查。
    # EN: STATUS counters / state machine checks.
    def st(case_):
        outs = frames.get(case_, [])
        ok(len(outs) == 1 and outs[0][1].kind == P.STATUS_R, case_ + " status frame")
        keys = ("boot state owner mode fault acquired sent drop_tx invalid_frame "
                "adc_overrun rx_crc_error actual_mhz").split()
        return dict(zip(keys, P.STATUS.unpack(outs[0][1].payload)))

    s = st("status_usb_cont")
    ok(s["boot"] == 123 and s["state"] == 1 and s["owner"] == 1 and s["mode"] == 2 and s["fault"] == 0, "status usb cont")
    ok(s["acquired"] == 4 and s["sent"] == 4 and s["drop_tx"] == 0 and s["invalid_frame"] == 0, "status counters")
    ok(s["adc_overrun"] == 0 and s["rx_crc_error"] == 0 and s["actual_mhz"] == 500000, "status misc")
    s = st("status_after_stop")
    ok(s["state"] == 0 and s["owner"] == 0 and s["mode"] == 0 and s["actual_mhz"] == 0, "status after stop idle")
    ok(s["acquired"] == 4 and s["sent"] == 4 and s["fault"] == 0, "status after stop counters")
    s = st("status_still_idle")
    ok(s["state"] == 0 and s["owner"] == 0 and s["actual_mhz"] == 0, "old START retry did not revive")
    s = st("status_after_linkloss")
    ok(s["state"] == 3 and s["owner"] == 0 and s["fault"] == 3 and s["mode"] == 0 and s["actual_mhz"] == 0, "status link loss")
    ok(s["acquired"] == 6 and s["sent"] == 6, "status link loss counters")
    s = st("status_after_linkup")
    ok(s["state"] == 3 and s["fault"] == 3, "fault persists after link up until START")
    s = st("status_after_heartbeat_timeout")
    ok(s["state"] == 3 and s["owner"] == 0 and s["fault"] == 2 and s["actual_mhz"] == 0, "status heartbeat timeout")
    ok(s["acquired"] == 6 and s["sent"] == 6, "status timeout counters")
    s = st("status_after_timeout") if "status_after_timeout" in frames else None

    # ZH: 所有主机请求必须是结构合法的官方帧。
    # EN: all host requests must be structurally valid official frames.
    for i, rr in enumerate(rows):
        if rr["direction"] == "host_to_board":
            blob = bytes.fromhex(rr["hex"])
            ok(blob[:2] == b'\xa5\x5a' and blob[2] == 1, "host line %d header" % (i + 1))
            n = struct.unpack_from("<H", blob, 4)[0]
            ok(len(blob) == 18 + n, "host line %d length" % (i + 1))
            ok(P.crc(blob[:-2]) == struct.unpack_from("<H", blob, len(blob)-2)[0], "host line %d crc" % (i + 1))

    if nfail:
        print("TRACE VALIDATION FAILED: %d" % nfail)
        return 1
    print("TRACE VALIDATION OK: %d frames, %d host requests, cases=%d" %
          (len(rows), sum(1 for x in rows if x["direction"] == "host_to_board"), len(frames)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
