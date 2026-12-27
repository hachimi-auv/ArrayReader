"ZH: 生成主机trace.jsonl，一个完整的模拟对话跟踪和\n互操作解码报告。  仅离线（无串行端口）。\n\nEN: Generate host trace.jsonl, a full simulated conversation trace and the\ninterop decode report.  Offline only (no serial ports)."
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))

from arrayreader import protocol as P
from arrayreader import simulator as S
from arrayreader import trace as TR
from arrayreader import interop
from arrayreader import recorder as R
from arrayreader.engine import Engine

OUTDIR = ROOT / "08_验证" / "待复验" / "双端01" / "host"


class Tap:
    def __init__(self, inner, port, log):
        self.inner = inner
        self.port = port
        self.log = log

    def write(self, data):
        self.log.append(("host_to_board", self.port, bytes(data)))
        return self.inner.write(data)

    def read(self):
        d = self.inner.read()
        if d:
            self.log.append(("board_to_host", self.port, bytes(d)))
        return d

    def close(self):
        return self.inner.close()

    def is_open(self):
        return self.inner.is_open()


def tap_engine(e, log):
    for pid, port in list(e.ports.items()):
        port.transport = Tap(port.transport, port, log)


def loop(e, cond, timeout=3.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        e.tick(); time.sleep(0.001)
        if cond():
            return True
    return bool(cond())


def parse_conversation(log, data_lens):
    streams = {}
    entries = []
    for direction, port, blob in log:
        role = port.role or 0
        k = (direction, role)
        if k not in streams:
            st = P.Stream()
            if direction == "board_to_host":
                st.data_len = data_lens.get(role)
            streams[k] = st
        frames = streams[k].feed(blob)
        for fr in frames:
            entries.append({"case": f"{fr.name().lower()}_{role}", "role": role,
                            "direction": direction, "hex": fr.pack().hex().upper(),
                            "origin": "host_simulator_test"})
    return entries


def main():
    OUTDIR.mkdir(parents=True, exist_ok=True)
    # 1) Canonical host->board trace via the formal encoders | ZH: 1) 通过正式编码器进行规范主机->板跟踪
    n = TR.write_trace(OUTDIR / "trace.jsonl")
    assert TR.verify_host_trace(OUTDIR / "trace.jsonl") == n
    print("trace.jsonl:", n, "lines")

    # 2) Full L1 dual-port conversation through the actual engine/simulator | ZH: 2) 通过实际引擎/模拟器进行完整的 L1 双端口对话
    log = []
    e = Engine()
    td = tempfile.TemporaryDirectory()
    report = {}
    try:
        vb = S.make_l1(roles=(1, 2), boot=123, next_sid=8)
        e.add_simulator(vb)
        tap_engine(e, log)
        loop(e, lambda: len(e.boards) == 1 and len(next(iter(e.boards.values())).ports) == 2, 3)
        key = next(iter(e.boards)); b = e.boards[key]
        assert b.app_version == "1.2.0" and b.hw_revision == "V1-mini"
        assert loop(e, lambda: b.temps.get(1) is not None and b.temps[1].status == 0, 2.5)
        report["temp_after_info"] = {"status": b.temps[1].status, "value_centi": b.temps[1].value_centi}
        ok, msg = e.start_capture(key, 2, False, 500000); assert ok, msg
        assert loop(e, lambda: b.state == "capturing", 2)
        recdir = Path(td.name) / "rec_l1"
        ok, _ = e.start_recording(key, recdir); assert ok
        loop(e, lambda: b.frames_total >= 160, 3)
        e.request_status(key)
        loop(e, lambda: b.status != {}, 1.5)
        ok, _ = e.stop_capture(key); assert ok
        loop(e, lambda: b.state == "idle", 2)
        report["frames_after_stop"] = b.frames_total
        report["gaps"] = b.gaps_total
        report["data_len"] = b.info.data_len
        rec = R.Recording(recdir)
        report["recording"] = {"n": rec.n, "rows": rec.rows, "cols": rec.cols,
                               "duration_s": round(rec.duration_s(), 3),
                               "counts": rec.manifest.get("counts")}
        assert rec.n >= 50
        csvp = Path(td.name) / "point_R1C1.csv"
        R.export_point_csv(rec, 0, 0, csvp)
        report["csv_bytes"] = csvp.stat().st_size
        rec.close()
        # single session | ZH: 单次会话
        ok, _ = e.start_capture(key, 2, True, 0); assert ok
        loop(e, lambda: b.state == "idle" and b.frames_total > report["frames_after_stop"], 2)
        report["single_frames_after"] = b.frames_total
        # isolated UART over-limit input on USB2 (direct encoder -> virtual firmware only) | ZH: USB2 上的隔离 UART 超限输入（直接编码器 -> 仅虚拟固件）
        p2 = e.ports[b.ports[2]]
        seq = 900
        f = P.encode_start(seq, 123, 2, False, 1, 500000)
        log.append(("host_to_board", p2, f.pack()))
        p2.transport.write(f.pack())
        loop(e, lambda: any(x["kind"] == "ACK" for x in []), 0.2)
        loop(e, lambda: b.state == "idle", 0.5); time.sleep(0.05); e.tick()
        report["uart_over_limit_sent"] = True
        # legal UART 10 Hz via direct encoder (port 2 is not chosen by default control port) | ZH: 通过直接编码器的合法 UART 10 Hz（默认控制端口未选择端口 2）
        f2 = P.encode_start(901, 123, 2, False, 1, 10000)
        log.append(("host_to_board", p2, f2.pack()))
        p2.transport.write(f2.pack()); e.tick(); time.sleep(0.05); e.tick()
        # find sid from board state then stop it | ZH: 从主板状态找到 sid 然后停止它
        sid = vb.sid
        report["uart_10hz_sid"] = sid
        if sid:
            st = P.encode_stop(902, sid)
            log.append(("host_to_board", p2, st.pack()))
            p2.transport.write(st.pack()); e.tick(); time.sleep(0.05); e.tick()
        report["state_after_all"] = b.state
    finally:
        e.shutdown(); td.cleanup()

    # 3) SIM 24x40 bidirectional: two single sessions, FWD then REV | ZH: 3) SIM 24x40 双向：两个单会话，FWD 然后 REV
    e2 = Engine()
    log2 = []
    try:
        vb2 = S.make_bidir("24x40", boot=123, next_sid=30)
        e2.add_simulator(vb2); tap_engine(e2, log2)
        loop(e2, lambda: len(e2.boards) == 1, 3)
        k2 = next(iter(e2.boards)); b2 = e2.boards[k2]
        assert b2.info.bidir is not None and b2.info.bidir.flags == 3
        for dr in (1, 2):
            ok, msg = e2.start_capture(k2, 2, True, 0, direction=dr); assert ok, msg
            loop(e2, lambda: b2.state == "idle" and b2.latest_codes is not None and
                 (b2.session is not None and b2.session.direction == dr and not b2.session.active), 2)
            print("SIM direction", dr, "sid", b2.session.sid, "size", b2.latest_codes.size)
        codes = b2.latest_codes
        report["sim24x40"] = {"rows": b2.rows, "cols": b2.cols, "n": int(codes.size),
                              "r1c1": float(__import__("arrayreader.r16", fromlist=["R16_LUT"]).R16_LUT[codes[0]]),
                              "last3_quality": []}
        from arrayreader import r16
        report["sim24x40"]["r1c1"] = float(r16.R16_LUT[codes[0]])
        report["sim24x40"]["r24c37"] = float(r16.R16_LUT[codes[23 * 40 + 36]])
        report["sim24x40"]["last3_quality"] = [r16.quality_of(int(x)) for x in codes[-3:]]
        report["sim24x40"]["sessions"] = 2
    finally:
        e2.shutdown()

    conv = parse_conversation(log, {1: 288, 2: 288}) + parse_conversation(log2, {1: 1920})
    with open(OUTDIR / "conversation.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for x in conv:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    rep = interop.analyse(OUTDIR / "conversation.jsonl")
    (OUTDIR / "interop_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str),
                                                 encoding="utf-8")
    print("conversation lines", len(conv), "flags", rep["flags"])
    print("errors", len(rep["summary"]["errors"]))
    assert not rep["summary"]["errors"]
    assert rep["flags"]["rate_limit_observed"] and rep["flags"]["ack_ok_observed"]
    assert rep["flags"]["has_144_points"] and rep["flags"]["has_temp_value"]
    (OUTDIR / "logs").mkdir(exist_ok=True)
    (OUTDIR / "logs" / "trace_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=1),
                                                         encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False)[:1200])


if __name__ == "__main__":
    main()
