"""ZH: 工作台交互与传感器库01 · 09 自定义整帧率：纯模型、引擎能力/慢速看门狗/运行中换速、
    可嵌入编辑控件、双语/主题/字号/窄窗截图与工程师交付证据。

EN: Workbench interaction and sensor library 01 · 09 custom frame rate: pure model, engine
    capability/slow watchdogs/runtime rate changes, embeddable editor, bilingual/theme/font/narrow
    screenshots and engineering evidence.

Run (isolated wrapper):
  python -B -X utf8 <root>/08_验证/待复验/1.3.0实测反馈01/integration/tools/run_test_isolated.py test_workbench09_rate.py <out_dir> <source_root>
Direct: python -B -X utf8 tests/test_workbench09_rate.py
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "09_帧率"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6.QtCore import QPoint, QPointF, Qt, QSettings, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from arrayreader import csv_export as CX
from arrayreader import i18n as I18N
from arrayreader import protocol as P
from arrayreader import rate_config as RC
from arrayreader import simulator as S
from arrayreader.engine import Engine
from arrayreader.ui import font_scale as FS
from arrayreader.ui import theme as TH
from arrayreader.ui.rate_editor import RateEditor, attach_rate_preferences, load_rate_preferences, save_rate_preferences
from arrayreader.version import APP_VERSION

APP = QApplication.instance() or QApplication([])
RES = {}
THEMES_USED = ["lavender", "graphite"]
FONT_SCALE_USED = [100, 150]
LANGS_USED = ["zh-CN", "en-US"]
WINDOWS_USED = [[360, 620], [520, 360], [360, 700]]


# ---------------------------------------------------------------------------
# Recording/runners | ZH: 记录与运行辅助
# ---------------------------------------------------------------------------
def pump(sec=0.05):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.003)
    APP.processEvents()


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc),
                     "trace": traceback.format_exc()[-7000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


# ---------------------------------------------------------------------------
# Fake clock & wire-capturing boards | ZH: 假时钟与抓包虚拟板
# ---------------------------------------------------------------------------
class FakeClock:
    "ZH: 手动推进的主机单调时钟与设备微秒时钟（可指定回绕前基准）。 EN: Manually advanced host monotonic clock and device microsecond clock (rollover base configurable)."

    def __init__(self, t: float = 1000.0, base_us: int = 1_000_000_000):
        self.t0 = float(t)
        self.t = float(t)
        self.base_us = int(base_us)
        self.us = int(base_us)

    def sync(self):
        self.us = self.base_us + int(round((self.t - self.t0) * 1_000_000.0))
        return self.us

    def advance(self, dt: float):
        self.t += float(dt)
        self.sync()
        return self.t

    def tick(self, engine: Engine, dt: float = 0.01):
        self.advance(dt)
        engine.tick(self.t)
        return self.t


def bind_clock(board, clock: FakeClock):
    board.now = lambda: clock.us
    return board


def enable_wire(board):
    "ZH: 包装虚拟板：记录写入帧/输出帧，并可按测试脚本丢弃 STOP/START ACK。 EN: Wrap a virtual board to capture written/output frames and optionally drop STOP/START ACKs for scripted tests."
    board.wire = []
    board.out_frames = []
    board.dropped = []
    board.drop_stop = False
    board.drop_start_acks = 0
    orig_feed = board.feed
    orig_send = board._send
    orig_take = board.take_output

    def feed(port_index, data, now_us=None):
        try:
            fr = P.unpack_frame(bytes(data))
            board.wire.append((board.roles[port_index], fr))
        except Exception:
            board.wire.append(("raw", bytes(data)))
        return orig_feed(port_index, data, now_us)

    def send(port_index, frame, now):
        if frame.kind == P.ACK and len(frame.payload) >= 2:
            orig, result = frame.payload[0], frame.payload[1]
            if orig == P.STOP and result == 0 and getattr(board, "drop_stop", False):
                board.dropped.append((port_index, frame))
                return
            if orig in (P.START, P.START_DIR) and result == 0 and getattr(board, "drop_start_acks", 0) > 0:
                board.drop_start_acks -= 1
                board.dropped.append((port_index, frame))
                return
        return orig_send(port_index, frame, now)

    def take_output(port_index):
        data = orig_take(port_index)
        if data:
            try:
                st = P.Stream()
                st.data_len = board.data_len
                for fr in st.feed(bytes(data)):
                    board.out_frames.append((board.roles[port_index], fr))
            except Exception:
                pass
        return data

    board.feed = feed
    board._send = send
    board.take_output = take_output
    return board


def enable_l1_quantize(board):
    "ZH: 让模拟板按候选 L1 固件公式量化 START ACK（数据速率随之使用 ACK 值），仅用于 122549 量化回显/录制/CSV 测试。 EN: Make a simulator quantise START ACK with the candidate L1 formula (data rate follows ACK), only for the 122549 display/record/CSV test."
    orig_ack = board._ack
    orig_hs = board._handle_start

    def ack(port_index, seq, orig, result, mhz=0, sid=None):
        if orig in (P.START, P.START_DIR) and result == 0 and mhz > 0:
            actual, _ = RC.l1_compute_actual_mhz(P.MODE_P2, int(mhz))
            board._last_quantized = int(actual)
            mhz = int(actual)
        return orig_ack(port_index, seq, orig, result, mhz, sid)

    def handle_start(pi, fr, now, direction):
        orig_hs(pi, fr, now, direction)
        if board.state == "continuous" and getattr(board, "_last_quantized", 0):
            board.mhz = board._last_quantized
            board.next_data_us = now + max(1, int(round(1_000_000_000 / board.mhz)))

    board._ack = ack
    board._handle_start = handle_start
    return board


def l1_wire(uid_byte: int, *, roles=(1,), max_acq: int = 520833, max_port=None, caps=None,
            mode_table=None, app_version="1.2.0", hw_revision="V1-mini", minor=1, **kw):
    "ZH: 构造带抓包能力的 12×12 L1 V1-mini 模拟板。 EN: Build a wire-capturing 12x12 L1 V1-mini simulator."
    if max_port is None:
        max_port = {1: 520833, 2: 10000}
    if caps is None:
        caps = {1: 7, 2: 3}
    board = S.VirtualBoard(model=1, uid=bytes([uid_byte]) * 12, rows=12, cols=12, boot=123,
                           minor=minor, fmt=1, map_id=1, app_version=app_version,
                           hw_revision=hw_revision, roles=tuple(roles), max_acq=int(max_acq),
                           max_port=max_port, caps=caps, next_sid=8, mode_table=mode_table, **kw)
    return enable_wire(board)


def sim32_wire(uid_byte: int = 0x32, **kw):
    board = S.make_bidir("32x32_interleaved", uid=bytes([uid_byte]) * 12, **kw)
    return enable_wire(board)


def boot_boards(*boards):
    "ZH: 创建无后台线程的 Engine、绑定假时钟并完成真实握手；返回 (engine, clock, keys, board_records)。 EN: Create a thread-less Engine, bind fake clocks, complete real handshakes, and return (engine, clock, keys, records)."
    clock = FakeClock()
    engine = Engine()
    for board in boards:
        bind_clock(board, clock)
        engine.add_simulator(board)
    for _ in range(500):
        clock.tick(engine, 0.01)
        if len(engine.boards) >= len(boards) and all(b.info is not None for b in engine.boards.values()):
            break
    assert len(engine.boards) == len(boards), (len(engine.boards), len(boards))
    keys = []
    for board in boards:
        uid_hex = board.uid.hex().upper()
        key = next(k for k, b in engine.boards.items() if b.uid_hex == uid_hex)
        keys.append(key)
    return engine, clock, keys, [engine.boards[k] for k in keys]


def drive(engine, clock, seconds: float, step: float = 0.01, until=None):
    end = clock.t + float(seconds)
    while clock.t < end:
        clock.tick(engine, step)
        if until is not None and until():
            return True
    return bool(until()) if until is not None else True


def wait_capturing(engine, clock, br, *, seconds: float = 1.0, step: float = 0.01):
    ok = drive(engine, clock, seconds, step, until=lambda: br.state == "capturing" and br.latest_codes is not None)
    assert ok, (br.state, br.last_error, br.frames_total)
    return ok


def wait_idle(engine, clock, br, *, seconds: float = 2.0, step: float = 0.01):
    ok = drive(engine, clock, seconds, step, until=lambda: br.state == "idle" and not (br.session and br.session.active))
    assert ok, (br.state, br.last_error)
    return ok


def frames(board, kind, role=None):
    return [fr for r, fr in (getattr(board, "wire", []) or []) if (role is None or r == role) and getattr(fr, "kind", None) == kind]


def out_frames(board, kind, role=None):
    return [fr for r, fr in (getattr(board, "out_frames", []) or []) if (role is None or r == role) and getattr(fr, "kind", None) == kind]


def starts(board, role=None):
    return frames(board, P.START, role) + frames(board, P.START_DIR, role)


def start_payload(fr):
    if fr.kind == P.START:
        boot, mode, flags, fmt, mhz = P.START_STRUCT.unpack(fr.payload)
        return {"kind": "START", "boot": boot, "mode": mode, "single": bool(flags & 1), "fmt": fmt, "mhz": mhz,
                "flags": flags, "sid": fr.sid}
    (boot, mode, flags, fmt, mhz, map_id, profile_id, profile_rev, direction) = P.START_DIR_STRUCT.unpack(fr.payload)
    return {"kind": "START_DIR", "boot": boot, "mode": mode, "single": bool(flags & 1), "fmt": fmt, "mhz": mhz,
            "flags": flags, "sid": fr.sid, "map_id": map_id, "profile_id": profile_id,
            "profile_rev": profile_rev, "direction": direction}


def ack_payload(fr):
    ack = P.parse_ack(fr.payload)
    return {"sid": fr.sid, "seq": fr.seq, "original": ack["original"], "result": ack["result"],
            "mhz": ack["mhz"]}


def cap_replace(cap: RC.RateCapability, **changes) -> RC.RateCapability:
    d = cap.as_dict()
    d.update(changes)
    return RC.RateCapability(**d)


def fake_info(**kw):
    "ZH: 纯能力判定用 INFO 替身（补齐 cap_single 便捷属性）。 EN: INFO stand-in for pure capability tests (adds convenience cap_single)."
    base = dict(minor=1, role=1, model=1, uid=bytes([0x44]) * 12, boot=123, rows=12, cols=12, fmt=1,
                map_id=1, max_acq=520833, max_port=520833, caps=7, app_version="1.2.0",
                hw_revision="V1-mini", app_semver=None, bidir=None, mode_table=(), attrs=True)
    base.update(kw)
    base["uid_hex"] = bytes(base["uid"]).hex().upper()
    base["cap_single"] = bool(int(base["caps"]) & 1)
    base["cap_continuous"] = bool(int(base["caps"]) & 2)
    base.pop("attrs", None)
    return type("InfoStub", (), base)()


# ===========================================================================
# 1. Pure model | ZH: 纯模型
# ===========================================================================
def test_pure_model():
    # ---- parsing / formatting | ZH: 解析与格式化
    ok_cases = {"123.456": 123456, "333.3": 333300, "8.125": 8125, "0.001": 1, "0.01": 10,
                "500": 500000, " 7.5 ": 7500, ".5": 500, "123.450": 123450, "+5": 5000,
                "4294967.295": 4294967295, "0.000": 0}
    for text, expect in ok_cases.items():
        kw = {"allow_zero": True} if expect == 0 else {}
        got = RC.parse_rate_text(text, **kw)
        assert got == expect, (text, got, expect)
        if got > 0:
            assert RC.parse_rate_text(RC.format_mhz(got)) == got, (text, got, RC.format_mhz(got))
    err_cases = [("empty", ""), ("empty", "   "), ("negative", "-1"), ("negative", "-0.001"),
                 ("zero", "0"), ("zero", "0.000"), ("nonfinite", "nan"), ("nonfinite", "inf"),
                 ("nonfinite", "Infinity"), ("exponent", "1e3"), ("exponent", "1E-3"),
                 ("exponent", "1.2e3"), ("ambiguous_thousands", "1,000"), ("ambiguous_thousands", "1 000"),
                 ("ambiguous_thousands", "1_000"), ("ambiguous_thousands", "1.2.3"),
                 ("ambiguous_thousands", "1,234.5"), ("ambiguous_thousands", "1.234,5"),
                 ("over_precision", "123.4567"), ("over_precision", "0.0001"), ("format", "5."),
                 ("format", "abc"), ("format", "1.2.3e"), ("out_of_range", "4294967.296"),
                 ("out_of_range", "999999999999")]
    for code, text in err_cases:
        try:
            RC.parse_rate_text(text)
        except RC.RateInputError as exc:
            assert exc.code == code, (text, exc.code, code)
            assert exc.key == RC.RATE_ERROR_KEYS[code]
        else:
            raise AssertionError(("expected parse error", code, text))
    # ZH/en both use "." and reject comma; explicit comma-decimal locale parses accordingly.
    assert RC.parse_rate_text("123.456", lang="en-US") == 123456
    try:
        RC.parse_rate_text("123,456", lang="zh-CN")
    except RC.RateInputError as exc:
        assert exc.code == "ambiguous_thousands"
    else:
        raise AssertionError("zh comma accepted")
    try:
        RC.parse_rate_text("123,456", lang="en-US")
    except RC.RateInputError as exc:
        assert exc.code == "ambiguous_thousands"
    else:
        raise AssertionError("en comma accepted")
    assert RC.parse_rate_text("123,456", lang="de-DE") == 123456
    for bad in ("1.234", "1.234,5"):
        try:
            RC.parse_rate_text(bad, lang="de-DE")
        except RC.RateInputError as exc:
            assert exc.code == "ambiguous_thousands", (bad, exc.code)
        else:
            raise AssertionError(("de ambiguous accepted", bad))
    fmt_cases = {1: "0.001", 10: "0.01", 100: "0.1", 122549: "122.549", 123456: "123.456",
                 333300: "333.3", 500000: "500", 10000: "10", 1000001: "1000.001",
                 123040: "123.04", 123400: "123.4", 4294967295: "4294967.295"}
    for mhz, text in fmt_cases.items():
        assert RC.format_mhz(mhz) == text, (mhz, RC.format_mhz(mhz), text)
    assert RC.format_mhz(True) == "—" and RC.format_mhz(-5) == "-0.005"
    assert RC.format_hz(122549) == "122.549 Hz"
    period_cases = {7500: "133.3 ms", 10000: "100 ms", 200: "5 s", 123456: "8.1 ms",
                    500000: "2 ms", 1: "1000 s", 8125: "123.1 ms", 333300: "3 ms"}
    for mhz, text in period_cases.items():
        assert RC.format_frame_period(mhz) == text, (mhz, RC.format_frame_period(mhz), text)
    assert abs(RC.frame_period_seconds(7500) - 0.1333333333) < 1e-6
    assert RC.frame_period_seconds(0) is None
    # presets only within cap; recent; cap; zero cap -> empty
    p10 = RC.build_presets(10000, [123456, 5000, 10000])
    kinds10 = [(p.mhz, p.kind) for p in p10]
    assert kinds10[0] == (10000, "cap") and (5000, "recent") in kinds10
    assert all(p.mhz <= 10000 for p in p10)
    assert not any(p.mhz == 123456 for p in p10)
    assert RC.build_presets(0, [10000]) == []
    p_usb1 = [(p.mhz, p.kind) for p in RC.build_presets(520833, [123456])]
    assert (520833, "cap") in p_usb1 and (123456, "recent") in p_usb1 and (500000, "common") in p_usb1
    assert not any(m == 1000000 for m, _ in p_usb1)
    # stepping & clamping
    assert RC.step_rate_mhz(10000, 1000, 520833) == 11000
    assert RC.step_rate_mhz(520000, 1000, 520833) == 520833
    assert RC.step_rate_mhz(100, -100, 520833) == 1
    assert RC.step_rate_mhz(10000, 1000, 0) == 0
    assert RC.step_rate_mhz(None, -1000, 10000) == 9000

    # ---- L1 timer model | ZH: L1 定时模型
    assert RC.l1_compute_actual_mhz(2, 123456) == (122549, 102)
    assert RC.l1_compute_actual_mhz(2, 499000) == (480769, 26)
    assert RC.l1_compute_actual_mhz(2, 500000) == (500000, 25)
    assert RC.l1_compute_actual_mhz(2, 520833) == (520833, 24)
    assert RC.l1_compute_actual_mhz(2, 520834) == (520833, 24)
    assert RC.l1_compute_actual_mhz(2, 10001) == (10000, 1250)
    info_ok = fake_info()
    model_real = RC.detect_timer_model(info_ok, source="serial", mode=2)
    assert model_real is not None and model_real.kind == "l1_v1mini" and model_real.quantized
    assert model_real.preview_ack(123456) == 122549 and model_real.preview_ack(499000) == 480769
    assert model_real.preview_ack(500000) == 500000
    assert model_real.neighbors(123456) == [125000, 123762, 121359, 120192], model_real.neighbors(123456)
    assert model_real.fw_version == "1.2.0" and model_real.hw_revision == "V1-mini"
    assert RC.detect_timer_model(info_ok, source="serial", mode=3).tick_us == 41
    for bad_info in (fake_info(app_version=None), fake_info(hw_revision=None), fake_info(model=2),
                     fake_info(rows=16, cols=16), fake_info(minor=0), fake_info(app_version="not-semver")):
        assert RC.detect_timer_model(bad_info, source="serial", mode=2) is None, bad_info
    sim_eff = RC.detect_timer_model(info_ok, source="sim", mode=2)
    assert sim_eff.kind == "sim_passthrough" and not sim_eff.quantized
    assert sim_eff.preview_ack(123456) == 123456 and sim_eff.neighbors(123456) == []
    sim_prev = RC.detect_timer_model(info_ok, source="sim", mode=2, sim_preview=True)
    assert sim_prev.kind == "l1_v1mini" and sim_prev.source == "sim_preview" and sim_prev.preview_ack(123456) == 122549
    assert RC.detect_timer_model(None, source="serial") is None

    # ---- watchdogs and slow stats | ZH: 看门狗与慢速统计
    wp500 = RC.watchdog_plan(500000, 500000)
    assert wp500.first_frame_s == 1.5 and wp500.inter_frame_s == 2.0, wp500
    wp1 = RC.watchdog_plan(1000, 1000)
    assert wp1.first_frame_s >= 1.5 and wp1.first_frame_s >= 2 * 1.0 + 0.5
    assert wp1.inter_frame_s >= 2.0 and wp1.inter_frame_s >= 3 * 1.0 + 0.5
    wp02 = RC.watchdog_plan(200, 200)
    assert wp02.period_s == 5.0 and wp02.first_frame_s >= 11.0 and wp02.inter_frame_s >= 16.0, wp02
    assert wp02.first_frame_s >= 1.5 and wp02.inter_frame_s >= 2.0
    wps = RC.watchdog_plan(0, 0, single=True)
    assert wps.first_frame_s == 1.5 and wps.inter_frame_s == 2.0
    wp_req = RC.watchdog_plan(0, 200)
    assert wp_req.derived_from_ack is False and wp_req.inter_frame_s >= 16.0
    wp_tiny = RC.watchdog_plan(1, 1)
    assert wp_tiny.period_s == 1000.0 and wp_tiny.first_frame_s >= 2000 and wp_tiny.inter_frame_s >= 3000
    st0 = RC.slow_rate_stats(now=1003.0, started_at=1000.0, frames=0, mhz_ack=200, mhz_req=200)
    assert st0.low_rate and st0.waiting_next_frame and st0.estimated_hz is None and st0.since_last_frame_s is None
    st1 = RC.slow_rate_stats(now=1005.2, started_at=1000.0, first_frame_at=1005.0, last_frame_at=1005.0,
                             frames=1, mhz_ack=200, mhz_req=200)
    assert st1.waiting_next_frame and st1.estimated_hz is None and abs(st1.since_last_frame_s - 0.2) < 1e-9
    st3 = RC.slow_rate_stats(now=1015.6, started_at=1000.0, first_frame_at=1005.0, last_frame_at=1015.0,
                             frames=3, mhz_ack=200, mhz_req=200)
    assert not st3.waiting_next_frame and abs(st3.estimated_hz - 0.2) < 1e-9
    assert abs(st3.spans_observed - 2.0) < 1e-9 and st3.frame_intervals == 2
    assert abs(st3.since_last_frame_s - 0.6) < 1e-9 and st3.inter_frame_limit_s >= 16.0
    st_hi = RC.slow_rate_stats(now=1000.5, started_at=1000.0, first_frame_at=1000.01, last_frame_at=1000.4,
                               frames=50, mhz_ack=500000, mhz_req=500000, recent_frames=40)
    assert not st_hi.low_rate and not st_hi.waiting_next_frame and st_hi.received_hz_1s == 40.0
    # long gap / ended session freeze since_last
    st_end = RC.slow_rate_stats(now=1030.0, started_at=1000.0, first_frame_at=1005.0, last_frame_at=1015.0,
                                frames=3, mhz_ack=200, mhz_req=200, ended_at=1016.0)
    assert abs(st_end.since_last_frame_s - 1.0) < 1e-9
    assert RC.format_since(0.55) == "550 ms" and RC.format_since(2.345) == "2.35 s"

    # ---- capability pure | ZH: 能力纯判定
    c_usb1 = RC.evaluate_capability(info=fake_info(), mode=2, direction=1, source="sim", role=1)
    assert c_usb1.continuous_ok and c_usb1.single_ok and c_usb1.limit_mhz == 520833
    c_usb2 = RC.evaluate_capability(info=fake_info(role=2, max_port=10000, caps=3), mode=2, direction=1,
                                    source="serial", role=2, board_present=True)
    assert c_usb2.continuous_ok and c_usb2.limit_mhz == 10000 and c_usb2.limit_source == "max_port"
    # cap == 0 must forbid and NEVER skip zero for another positive value
    cases_zero = [
        (fake_info(max_acq=0, max_port=520833), "max_acq"),
        (fake_info(max_acq=520833, max_port=0), "max_port"),
        (fake_info(mode_table=((2, 0),)), "mode"),
    ]
    for info, src in cases_zero:
        cap = RC.evaluate_capability(info=info, mode=2, direction=1)
        assert not cap.continuous_ok and cap.limit_mhz == 0 and cap.status == "zero_limit", (src, cap)
        assert cap.limit_source == src, (src, cap.limit_source)
        res = RC.validate_rate_request(10000, cap)
        assert not res.ok and res.code == "zero_limit"
    # bidir per-direction zero: FWD 0 blocked, REV 10000 allowed; never fallback to REV
    bi = P.BidirInfo(1, 3, 64, 11, 7, tuple(range(32)), tuple(range(32, 64)), ((2, 1, 0), (2, 2, 10000)))
    info_bi = fake_info(model=0xFF01, rows=32, cols=32, map_id=9, max_acq=10000, max_port=10000,
                        caps=3, bidir=bi, app_version=None, hw_revision=None)
    cap_fwd = RC.evaluate_capability(info=info_bi, mode=2, direction=1, source="sim")
    cap_rev = RC.evaluate_capability(info=info_bi, mode=2, direction=2, source="sim")
    assert not cap_fwd.continuous_ok and cap_fwd.status == "zero_limit" and cap_fwd.limit_source == "bidir"
    assert cap_rev.continuous_ok and cap_rev.limit_mhz == 10000
    # mode table: P2=50000, B=0; F absent
    info_mt = fake_info(mode_table=((2, 50000), (1, 0)), max_acq=200000, max_port=200000)
    c_mt = RC.evaluate_capability(info=info_mt, mode=2, direction=1)
    assert c_mt.continuous_ok and c_mt.limit_mhz == 50000 and c_mt.limit_source == "mode"
    c_mt_b = RC.evaluate_capability(info=info_mt, mode=1, direction=1)
    assert not c_mt_b.continuous_ok and c_mt_b.status == "zero_limit" and c_mt_b.limit_source == "mode"
    c_mt_f = RC.evaluate_capability(info=info_mt, mode=3, direction=1)
    assert not c_mt_f.continuous_ok and c_mt_f.status == "mode_unsupported"
    # legacy L1 without mode table only P2; direction FWD only
    assert not RC.evaluate_capability(info=fake_info(), mode=1, direction=1).continuous_ok
    assert not RC.evaluate_capability(info=fake_info(), mode=3, direction=1).continuous_ok
    assert RC.evaluate_capability(info=fake_info(max_acq=50000, max_port=60000), mode=2, direction=1).limit_source == "max_acq"
    # zero mode limit blocks single too (mode not announced); zero max_acq does not block single when caps.bit0 set
    info_mt0 = fake_info(mode_table=((2, 0),), caps=3)
    c_mt0 = RC.evaluate_capability(info=info_mt0, mode=2, direction=1, single=True)
    assert not c_mt0.ok and not c_mt0.single_ok and c_mt0.status == "single_unsupported"
    c_zero_single = RC.evaluate_capability(info=fake_info(max_acq=0, caps=3), mode=2, direction=1, single=True)
    assert c_zero_single.ok and c_zero_single.single_ok and c_zero_single.limit_mhz == 0
    r_single = RC.validate_rate_request(0, c_zero_single, single=True)
    assert r_single.ok and r_single.effective_mhz == 0 and r_single.code == "single_ignored"
    # caps.bit0 off => single forbidden
    c_no_single = RC.evaluate_capability(info=fake_info(caps=6), mode=2, direction=1)
    assert c_no_single.continuous_ok and not c_no_single.single_ok
    assert not RC.validate_rate_request(0, c_no_single, single=True).ok
    # continuous caps off
    c_no_cont = RC.evaluate_capability(info=fake_info(caps=1), mode=2, direction=1)
    assert not c_no_cont.continuous_ok and c_no_cont.status == "continuous_disabled" and c_no_cont.single_ok
    # conflict / readonly / no handshake / no board
    for kwargs, status in ((dict(controllable=False, conflict="x"), "conflict"),
                           (dict(controllable=False, readonly_reason="y"), "readonly"),
                           (dict(info=None), "no_handshake"),
                           (dict(board_present=False), "no_board")):
        kw = {"info": fake_info(), "mode": 2, "direction": 1}
        kw.update(kwargs)
        c = RC.evaluate_capability(**kw)
        assert not c.ok and c.status == status, (kwargs, c.status, status)
    # direction rules
    assert RC.evaluate_capability(info=fake_info(), mode=2, direction=2).status == "direction_unsupported"
    # validate exact limit & +0.001
    c520 = RC.evaluate_capability(info=fake_info(max_acq=520833, max_port=520833), mode=2, direction=1)
    assert RC.validate_rate_request(520833, c520).ok
    assert RC.validate_rate_request(520834, c520).code == "over_limit"
    assert RC.validate_rate_request(0, c520).code == "zero"
    assert RC.validate_rate_request(-1, c520).code == "negative"
    assert RC.validate_rate_request(True, c520).code == "not_int"

    # ---- preference keys/store | ZH: 偏好键与存储
    key_usb1 = RC.preference_key(source="sim", model=1, uid_hex="AB" * 12, role=1, mode=2, direction=1)
    key_usb2 = RC.preference_key(source="sim", model=1, uid_hex="AB" * 12, role=2, mode=2, direction=1)
    key_rev = RC.preference_key(source="sim", model=1, uid_hex="AB" * 12, role=1, mode=2, direction=2)
    assert len({key_usb1, key_usb2, key_rev}) == 3
    assert "COM" not in key_usb1 and key_usb1.startswith("sim|1|")
    assert RC.preference_key(source="serial", model=1, uid_hex="00" * 12, role=1, mode=2, direction=1) is None
    assert RC.preference_key(source="serial", model=1, uid_hex="FF" * 12, role=1, mode=2, direction=1) is None
    assert RC.preference_key(source="unknown", model=1, uid_hex="AB" * 12, role=1, mode=2, direction=1) is None
    assert RC.preference_key_for_info(fake_info(uid=bytes([0xAB]) * 12), source="serial", role=1, mode=2, direction=1) == key_usb1.replace("sim|", "serial|")
    assert RC.preference_key_for_info(fake_info(uid=bytes([0xAB]) * 12), source="serial", role=2, mode=2, direction=1) is None  # role mismatch
    prefs = RC.RatePreferences()
    prefs.remember_success(key_usb1, None, 123456, ack_mhz=122549)
    assert prefs.lookup(key_usb1) == 123456, "ACK value must never become preference"
    prefs.remember_success(None, "session|sim|1|AB|1|2|1", 250000)
    assert prefs.lookup(None, "session|sim|1|AB|1|2|1") == 250000
    assert prefs.recent_values()[:2] == [250000, 123456]
    doc = prefs.to_dict()
    assert key_usb1 in doc["preferences"] and doc["preferences"][key_usb1] == 123456
    assert not any(k.startswith("session|") for k in doc["preferences"])
    assert "session|" not in prefs.to_json()
    restored = RC.RatePreferences.from_dict(doc)
    assert restored.lookup(key_usb1) == 123456 and restored.lookup(None, "session|sim|1|AB|1|2|1") is None
    garbage = RC.RatePreferences.from_dict({"version": 1, "preferences": {
        "serial|1|ABABABABABABABABABABABAB|1|2|1": 10000, "serial:COM7|1|x": 10000,
        "sim|1|" + "AB" * 12 + "|1|2|1": 0, "bad": 10000}, "recent": [0, -1, 10000, 10000, 123456]})
    assert garbage.persisted_keys() == ["serial|1|" + "AB" * 12 + "|1|2|1"] and garbage.lookup(garbage.persisted_keys()[0]) == 10000
    assert garbage.recent_values() == [10000, 123456]
    assert not RC.is_valid_preference_key("serial|1|COM7|1|2|1")
    return {"parse_cases": len(ok_cases) + len(err_cases), "format_cases": len(fmt_cases),
            "timer": {"123456": RC.l1_compute_actual_mhz(2, 123456), "499000": RC.l1_compute_actual_mhz(2, 499000),
                      "500000": RC.l1_compute_actual_mhz(2, 500000)},
            "watchdog_0_2hz": wp02.as_dict(), "capability_ok": True, "preferences": True}


# ===========================================================================
# 2. Engine L1 USB1 custom rates/payload/prefs | ZH: 引擎 L1 USB1 自定义速率
# ===========================================================================
def test_engine_l1_usb1_rates_and_preferences():
    board = l1_wire(0x51, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap = engine.rate_capability(key, 2, 1)
        assert cap.continuous_ok and cap.single_ok and cap.limit_mhz == 520833 and cap.role == 1
        assert engine.validate_rate(key, 520833, 2, 1).ok
        assert engine.validate_rate(key, 520834, 2, 1).code == "over_limit"
        assert engine.validate_rate_text(key, "520.834", mode=2, direction=1)["code"] == "over_limit"
        vt = engine.validate_rate_text(key, "123.456", mode=2, direction=1)
        assert vt["ok"] and vt["mhz"] == 123456 and vt["effective_mhz"] == 123456
        assert engine.validate_rate(key, 0, 2, 1).code == "zero"
        assert engine.validate_rate(key, -5, 2, 1).code == "negative"

        # 123.456 Hz -> exact START payload, ACK handling, frames
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=123456, direction=1)
        assert ok, msg
        wait_capturing(engine, clock, br)
        start_frames = frames(board, P.START)
        assert len(start_frames) == 1, len(start_frames)
        sp = start_payload(start_frames[0])
        assert sp == {"kind": "START", "boot": 123, "mode": 2, "single": False, "fmt": 1,
                      "mhz": 123456, "flags": 0, "sid": 0}, sp
        ack_frames = [ack_payload(fr) for fr in out_frames(board, P.ACK) if ack_payload(fr)["original"] == P.START]
        assert ack_frames and ack_frames[0]["result"] == 0 and ack_frames[0]["mhz"] == 123456 and ack_frames[0]["sid"] != 0
        s1 = br.session
        assert s1 is not None and s1.mhz_req == 123456 and s1.mhz_ack == 123456 and not s1.single
        assert s1.sid == ack_frames[0]["sid"] and br.frames_total >= 1
        st = engine.rate_status(key, 2, 1)
        assert st["mhz_req_text"] == "123.456" and st["mhz_ack_text"] == "123.456"
        assert not st["waiting_ack"] and st["session_active"]
        assert any("123.456" in e.text for e in engine.events)
        # stop and check STOP payload targets old sid only
        ok, msg = engine.stop_capture(key)
        assert ok, msg
        wait_idle(engine, clock, br)
        stops = frames(board, P.STOP)
        assert len(stops) == 1 and stops[0].sid == s1.sid and stops[0].sid != 0, [(s.sid) for s in stops]

        # 333.3 Hz -> payload + session + preference (request value)
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=333300, direction=1)
        assert ok, msg
        wait_capturing(engine, clock, br)
        sp2 = start_payload(frames(board, P.START)[-1])
        assert sp2["mhz"] == 333300 and sp2["boot"] == 123 and sp2["mode"] == 2 and sp2["single"] is False
        s2 = br.session
        assert s2.mhz_req == 333300 and s2.mhz_ack == 333300 and s2.sid != s1.sid
        assert s2.segment_index == 1 and s2.segment_kind == "restart" and s2.previous_sid == s1.sid
        pref = engine.rate_preference_context(key, 2, 1)
        assert pref["stable_key"] and pref["mhz"] == 333300 and "COM" not in pref["stable_key"]
        assert engine.rate_preferences.recent_values()[:2] == [333300, 123456]
        assert engine.rate_preferences.to_dict()["preferences"][pref["stable_key"]] == 333300
        ok, _ = engine.stop_capture(key)
        wait_idle(engine, clock, br)

        # Single read ignores rate, sends 0, succeeds even with an over-limit argument, and never changes preference
        n_starts = len(frames(board, P.START))
        ok, msg = engine.start_capture(key, mode=2, single=True, mhz=999999999, direction=1)
        assert ok, msg
        drive(engine, clock, 0.2, 0.01, until=lambda: br.state == "idle" and br.frames_total >= 1)
        sp_single = start_payload(frames(board, P.START)[-1])
        assert sp_single["single"] is True and sp_single["mhz"] == 0 and sp_single["flags"] == 1, sp_single
        single_session = br.session
        assert single_session.single and single_session.mhz_req == 0 and single_session.mhz_ack == 0
        assert len(frames(board, P.START)) == n_starts + 1
        pref_after = engine.rate_preference_context(key, 2, 1)
        assert pref_after["mhz"] == 333300, "single must not overwrite continuous preference"
        assert br.state == "idle"
        return {"start_123456": sp, "ack_123456": ack_frames[0], "start_333_3": sp2,
                "single_payload": sp_single, "pref_key": pref["stable_key"],
                "recent": engine.rate_preferences.recent_values()}
    finally:
        engine.shutdown()


# ===========================================================================
# 3. USB2 limits + zero capability | ZH: USB2 上限与零能力
# ===========================================================================
def test_engine_usb2_and_zero_cap():
    # --- USB2 only: 10 Hz cap, 7.5 legal, 10.001 rejected before wire
    board = l1_wire(0x52, roles=(2,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap = engine.rate_capability(key, 2, 1)
        assert cap.continuous_ok and cap.limit_mhz == 10000 and cap.limit_source == "max_port" and cap.role == 2
        vt = engine.validate_rate_text(key, "10.001", mode=2, direction=1)
        assert not vt["ok"] and vt["code"] == "over_limit" and "当前声明上限 10 Hz" in vt["message"]
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=7500, direction=1)
        assert ok, msg
        wait_capturing(engine, clock, br)
        assert start_payload(frames(board, P.START, role=2)[-1])["mhz"] == 7500
        assert br.session.mhz_req == 7500 and br.session.mhz_ack == 7500
        assert abs(engine.rate_stats(key)["period_s"] - 0.1333333333) < 1e-6
        stop_wire_count = len(frames(board, P.STOP, role=2))
        engine.stop_capture(key)
        wait_idle(engine, clock, br)
        # 10.001 rejected before any START is written; engine state/preferences unchanged
        pref_before = engine.rate_preference_context(key, 2, 1)["mhz"]
        starts_before = len(frames(board, P.START, role=2))
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10001, direction=1)
        assert not ok and "当前声明上限 10 Hz" in msg and "10.001" in msg, msg
        assert len(frames(board, P.START, role=2)) == starts_before, "over-limit START must not reach wire"
        assert br.state == "idle" and engine.rate_preference_context(key, 2, 1)["mhz"] == pref_before
        # legal max 10 Hz accepted; +0.001 rejected after stop
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10000, direction=1)
        assert ok, msg
        wait_capturing(engine, clock, br)
        assert start_payload(frames(board, P.START, role=2)[-1])["mhz"] == 10000
        assert br.session.mhz_ack == 10000
        engine.stop_capture(key)
        wait_idle(engine, clock, br)
        starts_after_max = len(frames(board, P.START, role=2))
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10001, direction=1)
        assert not ok and "当前声明上限 10 Hz" in msg
        assert len(frames(board, P.START, role=2)) == starts_after_max
        usb2 = {"limit": 10000, "source": cap.limit_source, "start_7500": 7500, "reject_message": msg,
                "stop_wire": stop_wire_count, "starts": starts_after_max}
    finally:
        engine.shutdown()

    # --- zero cap: max_acq=0 with positive max_port must forbid continuous (never skip zero)
    board = l1_wire(0x53, roles=(1,), max_acq=0, max_port=520833, caps=3)
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap = engine.rate_capability(key, 2, 1)
        assert not cap.continuous_ok and cap.limit_mhz == 0 and cap.status == "zero_limit" and cap.limit_source == "max_acq"
        assert cap.single_ok, "caps.bit0 single is independent of continuous limit 0"
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10000, direction=1)
        assert not ok and "0" in msg and "max_acq" in msg, msg
        assert not frames(board, P.START) and not frames(board, P.START_DIR), "zero-cap START must not be sent"
        assert br.state == "idle"
        assert not engine.validate_rate(key, 10000, 2, 1).ok
        # single still allowed and sends 0
        ok, msg = engine.start_capture(key, mode=2, single=True, mhz=500000, direction=1)
        assert ok, msg
        drive(engine, clock, 0.15, 0.01, until=lambda: br.state == "idle" and br.frames_total >= 1)
        sp = start_payload(frames(board, P.START)[-1])
        assert sp["single"] is True and sp["mhz"] == 0, sp
        zero_acq = {"status": cap.status, "source": cap.limit_source, "message": msg,
                    "single_payload": sp, "single_started": True}
    finally:
        engine.shutdown()

    # --- zero max_port with positive max_acq
    board = l1_wire(0x54, roles=(1,), max_acq=520833, max_port=0, caps=3)
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap = engine.rate_capability(key, 2, 1)
        assert not cap.continuous_ok and cap.limit_mhz == 0 and cap.limit_source == "max_port"
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=1, direction=1)
        assert not ok and "max_port" in msg and not frames(board, P.START)
        zero_port = {"source": cap.limit_source, "message": msg}
    finally:
        engine.shutdown()

    # --- mode_table entry 0 forbids continuous and single (mode not announced); no fallback to max fields
    board = l1_wire(0x55, roles=(1,), max_acq=520833, max_port=520833, caps=3, mode_table=((2, 0),))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap = engine.rate_capability(key, 2, 1)
        assert not cap.continuous_ok and cap.status == "zero_limit" and cap.limit_source == "mode" and not cap.single_ok
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10000, direction=1)
        assert not ok and "0" in msg and ("当前模式" in msg or "mode" in msg), msg
        ok2, msg2 = engine.start_capture(key, mode=2, single=True, mhz=0, direction=1)
        assert not ok2, "mode_table zero must not allow single"
        assert not frames(board, P.START) and not frames(board, P.START_DIR)
        zero_mode = {"source": cap.limit_source, "message": msg, "single_message": msg2}
    finally:
        engine.shutdown()

    # --- caps.bit1 off (continuous not offered) with positive limits
    board = l1_wire(0x56, roles=(1,), caps=1)
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap = engine.rate_capability(key, 2, 1)
        assert cap.status == "continuous_disabled" and cap.single_ok
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10000, direction=1)
        assert not ok and "连续" in msg and not frames(board, P.START)
        no_cont = {"message": msg, "status": cap.status}
    finally:
        engine.shutdown()
    return {"usb2": usb2, "zero_max_acq": zero_acq, "zero_max_port": zero_port,
            "zero_mode_table": zero_mode, "continuous_disabled": no_cont}


# ===========================================================================
# 4. SIM-32 FWD/REV START_DIR payloads | ZH: 32×32 双向 START_DIR 负载
# ===========================================================================
def test_engine_sim32_fwd_rev_and_reject():
    board = sim32_wire(0x32)
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap = engine.rate_capability(key, 2, 1)
        assert cap.continuous_ok and cap.limit_mhz == 10000 and cap.limit_source == "bidir"
        assert engine.rate_capability(key, 2, 2).continuous_ok
        assert engine.rate_capability(key, 1, 1).status == "mode_unsupported"
        results = {}
        for direction in (1, 2):
            n_before = len(frames(board, P.START_DIR))
            ok, msg = engine.start_capture(key, mode=2, single=False, mhz=8125, direction=direction)
            assert ok, msg
            wait_capturing(engine, clock, br)
            assert len(frames(board, P.START_DIR)) == n_before + 1
            fr = frames(board, P.START_DIR)[-1]
            sp = start_payload(fr)
            assert sp == {"kind": "START_DIR", "boot": 123, "mode": 2, "single": False, "fmt": 1,
                          "mhz": 8125, "flags": 0, "sid": 0, "map_id": 9, "profile_id": 11,
                          "profile_rev": 7, "direction": direction}, sp
            assert br.session.direction == direction and br.session.mhz_req == 8125 and br.session.mhz_ack == 8125
            assert br.latest_codes is not None and br.latest_codes.size == 1024
            ok, _ = engine.stop_capture(key)
            wait_idle(engine, clock, br)
            # 10.001 rejected before wire for this direction
            n_before_reject = len(frames(board, P.START_DIR))
            ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10001, direction=direction)
            assert not ok and "当前声明上限 10 Hz" in msg, msg
            assert len(frames(board, P.START_DIR)) == n_before_reject, "over-limit START_DIR must not reach wire"
            assert br.state == "idle"
            results[str(direction)] = {"payload": sp, "reject_message": msg}
        # legal max 10 Hz for FWD and REV
        for direction in (1, 2):
            ok, msg = engine.start_capture(key, mode=2, single=False, mhz=10000, direction=direction)
            assert ok, msg
            wait_capturing(engine, clock, br)
            assert br.session.mhz_ack == 10000 and br.session.direction == direction
            engine.stop_capture(key)
            wait_idle(engine, clock, br)
        return {"fwd": results["1"], "rev": results["2"], "starts": len(frames(board, P.START_DIR))}
    finally:
        engine.shutdown()


# ===========================================================================
# 5. Quantized ACK 122549: display/record/CSV metadata/preference | ZH: 量化 ACK 回显/记录/CSV
# ===========================================================================
def test_quantized_ack_record_csv():
    board = l1_wire(0x57, roles=(1,))
    enable_l1_quantize(board)
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    td = tempfile.TemporaryDirectory(prefix="wb09_rate_ack_")
    try:
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=123456, direction=1)
        assert ok, msg
        wait_capturing(engine, clock, br, seconds=1.0, step=0.01)
        s = br.session
        assert s.mhz_req == 123456 and s.mhz_ack == 122549, (s.mhz_req, s.mhz_ack)
        ack = [ack_payload(fr) for fr in out_frames(board, P.ACK) if ack_payload(fr)["original"] == P.START][0]
        assert ack["mhz"] == 122549 and ack["result"] == 0
        st = engine.rate_status(key, 2, 1)
        assert st["mhz_req_text"] == "123.456" and st["mhz_ack_text"] == "122.549"
        assert st["stats"]["mhz_ack"] == 122549
        assert any("122.549" in e.text for e in engine.events), "ACK log must keep 0.001 decimals"
        pref = engine.rate_preference_context(key, 2, 1)
        assert pref["mhz"] == 123456, "preference must be requested value, not quantized ACK"
        assert engine.rate_preferences.recent_values()[0] == 123456
        # record for a few frames
        rec_dir = Path(td.name) / "rec_ack"
        ok, path = engine.start_recording(key, rec_dir)
        assert ok, path
        drive(engine, clock, 0.18, 0.01)
        ok, path = engine.stop_recording(key)
        assert ok, path
        engine.stop_capture(key)
        wait_idle(engine, clock, br)
        manifest = json.loads((rec_dir / "manifest.json").read_text(encoding="utf-8"))
        ms = manifest["session"]
        assert ms["mhz_req"] == 123456 and ms["mhz_ack"] == 122549
        assert ms["mhz_req_hz"] == "123.456" and ms["mhz_ack_hz"] == "122.549"
        assert ms["segment_index"] == 0 and ms["segment_kind"] == "initial"
        # CSV export metadata through public source summary (task 08) and a real metadata export
        csv_meta = {}
        src = CX.RecordingSource(str(rec_dir))
        summary = src.summary()
        sess = summary.get("session") or {}
        assert sess.get("mhz_req") == 123456 and sess.get("mhz_ack") == 122549, sess
        csv_meta["summary_session"] = {k: sess.get(k) for k in ("mhz_req", "mhz_ack")}
        out_dir = Path(td.name) / "csvout"
        out_dir.mkdir(parents=True, exist_ok=True)
        sel = CX.Selection(content="full_array", layout="wide", measures=("ohm",))
        res = CX.export_csv(CX.RecordingSource(str(rec_dir)), sel, target_dir=out_dir, name="rate_meta")
        ok_flag = bool(getattr(res, "ok", False) or (isinstance(res, dict) and res.get("ok")))
        assert ok_flag, getattr(res, "message", res)
        meta_files = list(out_dir.glob("rate_meta*.json"))
        assert meta_files, [p.name for p in out_dir.iterdir()]
        meta_doc = json.loads(meta_files[0].read_text(encoding="utf-8"))
        blob = json.dumps(meta_doc, ensure_ascii=False)
        assert '"mhz_ack": 122549' in blob or '"mhz_ack":122549' in blob, blob[:500]
        assert '"mhz_req": 123456' in blob or '"mhz_req":123456' in blob, blob[:500]
        csv_meta["metadata_files"] = [p.name for p in meta_files]
        csv_meta["metadata_has_mhz"] = [123456, 122549]
        # editor display with the same engine
        ed = RateEditor(prefs=engine.rate_preferences)
        ed.show()
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.05)
        assert "请求 123.456 → 板端确认 122.549 Hz" == ed.ack_label.text(), ed.ack_label.text()
        assert ed.current_text() == "123.456", ed.current_text()
        ed.close()
        return {"ack": ack, "requested_text": st["mhz_req_text"], "confirmed_text": st["mhz_ack_text"],
                "preference": pref["mhz"], "manifest_session": {k: ms[k] for k in ("mhz_req", "mhz_ack", "mhz_req_hz", "mhz_ack_hz")},
                "csv": csv_meta}
    finally:
        engine.shutdown()
        td.cleanup()


# ===========================================================================
# 6. Slow rate 0.2 Hz: three periods, stats, wrap, removal, watchdog bounds | ZH: 慢速采集
# ===========================================================================
def test_slow_rate_watchdogs_and_removal():
    base_wrap = 0xFFFF0000
    board = l1_wire(0x58, roles=(1,))
    clock = FakeClock(t=1000.0, base_us=base_wrap)
    engine = Engine()
    try:
        bind_clock(board, clock)
        engine.add_simulator(board)
        for _ in range(500):
            clock.tick(engine, 0.01)
            if engine.boards and next(iter(engine.boards.values())).info is not None:
                break
        key = next(iter(engine.boards))
        br = engine.boards[key]
        ok, msg = engine.start_capture(key, mode=2, single=False, mhz=200, direction=1)
        assert ok, msg
        # t=0..4s: no frame yet, old 1.5s watchdog would have killed it; adaptive first limit is 11s
        drive(engine, clock, 4.0, 0.05)
        assert br.state == "waiting_first" and br.session is not None and br.session.active, (br.state, br.last_error)
        mid = engine.rate_stats(key, now=clock.t)
        assert mid["low_rate"] and mid["waiting_next_frame"] and mid["estimated_hz"] is None and mid["frames"] == 0
        assert mid["first_frame_limit_s"] >= 11.0
        # advance to 15.6s: frames at 5s, 10s, 15s across wrapped device u32 timestamps
        drive(engine, clock, 11.6, 0.05)
        assert br.state == "capturing" and br.session.active, (br.state, br.last_error, br.frames_total)
        assert br.frames_total >= 3 and br.gaps_total == 0 and br.duplicates_total == 0
        owner = engine.ports[br.ports[1]]
        assert owner.cmd_counts.get(P.PING, 0) >= 20, owner.cmd_counts
        assert br.last_ping_ack > clock.t - 1.0, (br.last_ping_ack, clock.t)
        st = engine.rate_stats(key, now=clock.t)
        assert st["low_rate"] and not st["waiting_next_frame"] and st["frames"] >= 3
        assert abs(st["estimated_hz"] - 0.2) < 0.02, st["estimated_hz"]
        assert st["spans_observed"] >= 1.8 and st["inter_frame_limit_s"] >= 16.0
        assert abs(st["since_last_frame_s"] - 0.6) < 0.15, st["since_last_frame_s"]
        assert st["last_frame_at"] is not None and st["frame_intervals"] >= 2
        # wrapped device timestamps: latest_us near wrap crossed and became smaller than first
        latest = br.latest_us
        assert isinstance(latest, int) and 0 <= latest <= 0xFFFFFFFF
        assert latest < base_wrap, (latest, base_wrap)
        # real removal is detected immediately (independent of slow-data watchdog)
        t_remove = clock.t
        engine.disconnect_port(owner.id, "simulated removal")
        assert br.state == "lost" and br.session is not None and not br.session.active
        assert br.session.end_at is not None and br.session.end_at >= t_remove
        assert br.last_stop_reason
        slow = {"frames": br.frames_total, "ping_count": owner.cmd_counts.get(P.PING, 0),
                "stats": {k: st[k] for k in ("frames", "estimated_hz", "spans_observed", "since_last_frame_s",
                                             "waiting_next_frame", "low_rate", "first_frame_limit_s", "inter_frame_limit_s")},
                "wrapped_latest_us": latest, "removed_state": br.state}
    finally:
        engine.shutdown()

    # Inter-frame adaptive watchdog with a board that stops emitting after 2 frames but still ACKs PING
    board2 = l1_wire(0x59, roles=(1,))
    engine2, clock2, keys2, recs2 = boot_boards(board2)
    key2, br2 = keys2[0], recs2[0]
    try:
        emitted = {"n": 0}
        orig_emit = board2._emit_data

        def emit_limited(at_us):
            if emitted["n"] >= 2:
                return
            emitted["n"] += 1
            return orig_emit(at_us)

        board2._emit_data = emit_limited
        ok, msg = engine2.start_capture(key2, mode=2, single=False, mhz=200, direction=1)
        assert ok, msg
        drive(engine2, clock2, 25.9, 0.05)  # frames at 5s,10s; 15.9s after last frame < 16s limit
        assert br2.state == "capturing", (br2.state, br2.last_error, clock2.t, br2.last_data_at)
        assert br2.frames_total == 2 and br2.session.active
        drive(engine2, clock2, 0.5, 0.05)   # 16.4s > 16.0s inter limit -> lost exactly then
        assert br2.state == "lost" and not br2.session.active, (br2.state, br2.last_error, clock2.t)
        assert engine2.ports[br2.ports[1]].cmd_counts.get(P.PING, 0) >= 20, "control PING must continue independently"
        bound = {"frames_before_timeout": 2, "state_at_25_9s": "capturing", "lost_by_26_4s": br2.state,
                 "inter_limit_s": RC.watchdog_plan(200, 200).inter_frame_s}
    finally:
        engine2.shutdown()
    return {"slow_0_2hz": slow, "watchdog_bounds": bound}


# ===========================================================================
# 7. Dual-board rate change, cancel, recording protection, timeline segments | ZH: 双板换速
# ===========================================================================
def test_rate_change_dual_board_flow():
    ba, bb = l1_wire(0x61, roles=(1,)), l1_wire(0x62, roles=(1,))
    engine, clock, keys, recs = boot_boards(ba, bb)
    (ka, ra), (kb, rb) = (keys[0], recs[0]), (keys[1], recs[1])
    try:
        assert engine.start_capture(ka, 2, False, 123456, 1)[0]
        assert engine.start_capture(kb, 2, False, 333300, 1)[0]
        wait_capturing(engine, clock, ra)
        wait_capturing(engine, clock, rb)
        sid_a0, sid_b0 = ra.session.sid, rb.session.sid
        starts_a0, starts_b0 = len(starts(ba)), len(starts(bb))
        stops_a0, stops_b0 = len(frames(ba, P.STOP)), len(frames(bb, P.STOP))
        frames_b0 = rb.frames_total
        # ---- request is pending only: no STOP/START sent; capture continues
        ok, msg = engine.request_rate_change(ka, 250000)
        assert ok, msg
        assert engine.rate_change_status(ka)["phase"] == "pending"
        assert engine.rate_change_status(ka)["can_confirm"] is True
        drive(engine, clock, 0.1, 0.02)
        assert len(frames(ba, P.STOP)) == stops_a0 and len(starts(ba)) == starts_a0
        assert ra.state == "capturing" and ra.session.sid == sid_a0 and ra.session.active
        assert rb.frames_total > frames_b0 and rb.state == "capturing"
        # ---- cancel before confirm: no STOP, same session continues; confirm after cancel is rejected
        ok, msg = engine.cancel_rate_change(ka)
        assert ok, msg
        assert engine.rate_change_status(ka)["phase"] == "cancelled"
        drive(engine, clock, 0.1, 0.02)
        assert len(frames(ba, P.STOP)) == stops_a0 and len(starts(ba)) == starts_a0
        assert ra.session.sid == sid_a0 and ra.session.active and ra.state == "capturing"
        ok, msg = engine.confirm_rate_change(ka)
        assert not ok and "待确认" in msg
        assert len(frames(ba, P.STOP)) == stops_a0 and len(starts(ba)) == starts_a0
        # ---- recording protection: active writer and pending-draft guard both refuse without STOP
        rec_dir = Path(tempfile.mkdtemp(prefix="wb09_rate_rec_"))
        ok, path = engine.start_recording(ka, rec_dir / "rec")
        assert ok, path
        n_rec = ra.recorder.n
        n_stops, n_starts = len(frames(ba, P.STOP)), len(starts(ba))
        ok, msg = engine.request_rate_change(ka, 250000)
        assert not ok and "录制中" in msg, msg
        drive(engine, clock, 0.12, 0.02)
        assert len(frames(ba, P.STOP)) == n_stops and len(starts(ba)) == n_starts
        assert ra.recorder is not None and ra.recorder.n >= n_rec and ra.session.sid == sid_a0
        assert engine.rate_change_status(ka)["phase"] == "cancelled"  # unchanged final status
        ok, _ = engine.stop_recording(ka)
        assert ok
        engine.recording_guard = lambda board_key, board: "pending draft pending" if board_key == ka else None
        ok, msg = engine.request_rate_change(ka, 250000)
        assert not ok and "pending draft" in msg, msg
        engine.recording_guard = None
        assert len(frames(ba, P.STOP)) == n_stops and len(starts(ba)) == n_starts
        # ---- switching target while A pending: B changes independently; A stays untouched until cancelled
        ok, msg = engine.request_rate_change(ka, 200000)
        assert ok, msg
        ok, msg = engine.request_rate_change(kb, 200000)
        assert ok, msg
        ok, msg = engine.confirm_rate_change(kb)
        assert ok, msg
        drive(engine, clock, 1.0, 0.02, until=lambda: rb.rate_change and rb.rate_change.get("phase") == "done")
        assert rb.rate_change["phase"] == "done", rb.rate_change
        assert rb.session.mhz_req == 200000 and rb.session.mhz_ack == 200000 and rb.session.sid != sid_b0
        assert len(frames(ba, P.STOP)) == n_stops, "changing B must not STOP A"
        assert ra.session.sid == sid_a0 and ra.session.active and ra.state == "capturing"
        assert engine.rate_change_status(ka)["phase"] == "pending"
        ok, _ = engine.cancel_rate_change(ka)
        drive(engine, clock, 0.05, 0.01)
        assert len(frames(ba, P.STOP)) == n_stops and ra.session.sid == sid_a0 and ra.session.active
        # ---- real change on A (250000): STOP -> ACK -> revalidate -> START -> new sid, one segment added
        ok, msg = engine.request_rate_change(ka, 250000)
        assert ok, msg
        assert engine.rate_change_status(ka)["phase"] == "pending"
        old_a = ra.session
        stops_before, starts_before = len(frames(ba, P.STOP, role=1)), len(starts(ba, role=1))
        b_stops_before, b_starts_before = len(frames(bb, P.STOP)), len(starts(bb))
        ok, msg = engine.confirm_rate_change(ka)
        assert ok, msg
        drive(engine, clock, 1.0, 0.02, until=lambda: ra.rate_change and ra.rate_change.get("phase") == "done")
        rc = engine.rate_change_status(ka)
        assert rc["phase"] == "done" and rc["error_code"] == "", rc
        assert rc["old_sid"] == sid_a0 and rc["new_sid"] == ra.session.sid and rc["new_sid"] != rc["old_sid"]
        assert rc["requested_mhz"] == 250000 and rc["new_mhz_req"] == 250000 and rc["new_mhz_ack"] == 250000
        assert rc["old_mhz_req"] == 123456 and rc["old_mhz_ack"] == 123456
        assert rc["old_stopped"] is True and "error_message" in rc
        assert not old_a.active and old_a.end_at is not None
        assert ra.session.active and ra.state == "capturing" and ra.session.mhz_req == 250000 and ra.session.mhz_ack == 250000
        assert ra.session.segment_index == 1 and ra.session.segment_kind == "rate_change" and ra.session.previous_sid == sid_a0
        segs = engine.timeline_segments(ka)
        assert [s["kind"] for s in segs] == ["initial", "rate_change"], [s["kind"] for s in segs]
        assert segs[-1]["sid"] == ra.session.sid and segs[-1]["mhz_req"] == 250000 and segs[-1]["previous_sid"] == sid_a0
        a_stops = frames(ba, P.STOP, role=1)
        assert len(a_stops) == stops_before + 1 and a_stops[-1].sid == sid_a0 and a_stops[-1].sid != 0
        assert len(starts(ba, role=1)) == starts_before + 1
        sp_new = start_payload(starts(ba, role=1)[-1])
        assert sp_new["mhz"] == 250000 and sp_new["sid"] == 0 and sp_new["boot"] == 123, sp_new
        # no global STOP (sid 0) anywhere; B untouched
        assert all(fr.sid != 0 for fr in frames(ba, P.STOP) + frames(bb, P.STOP))
        assert len(frames(bb, P.STOP)) == b_stops_before and len(starts(bb)) == b_starts_before
        assert rb.state == "capturing" and rb.session.sid != sid_b0 and rb.session.mhz_req == 200000
        # preference A now 250000 (requested), B 200000
        pa = engine.rate_preference_context(ka, 2, 1)
        pb = engine.rate_preference_context(kb, 2, 1)
        assert pa["mhz"] == 250000 and pb["mhz"] == 200000
        assert engine.rate_preferences.to_dict()["preferences"][pa["stable_key"]] == 250000
        # single session cannot change rate
        engine.stop_capture(ka)
        wait_idle(engine, clock, ra)
        ok, msg = engine.start_capture(ka, 2, True, 0, 1)
        assert ok, msg
        drive(engine, clock, 0.2, 0.01, until=lambda: ra.state == "idle" and ra.frames_total > 0)
        ok, msg = engine.request_rate_change(ka, 20000)
        assert not ok and "单次读取" in msg, msg
        assert engine.rate_change_status(ka) is None or engine.rate_change_status(ka)["phase"] != "pending"
        return {"cancel_no_stop": True, "recording_guard": True, "switch_target": True,
                "sid_old": sid_a0, "sid_new": ra.session.sid, "segments": [s["kind"] for s in segs],
                "a_stop_count": len(frames(ba, P.STOP)), "b_stop_count": len(frames(bb, P.STOP)),
                "a_start_count": len(starts(ba)), "rc": {k: rc[k] for k in ("old_sid", "new_sid", "old_stopped", "new_mhz_ack")},
                "prefs": {"a": pa["mhz"], "b": pb["mhz"]}}
    finally:
        engine.shutdown()


# ===========================================================================
# 8. Timeouts, late ACKs, revalidation, reconnect, in-flight cancel | ZH: 超时/迟到/复核/重连
# ===========================================================================
def test_rate_change_timeouts_late_ack_revalidate_reconnect():
    # ---- STOP timeout + late STOP ACK ignored
    board = l1_wire(0x63, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        engine.start_capture(key, 2, False, 10000, 1)
        wait_capturing(engine, clock, br)
        old_sid = br.session.sid
        old_session = br.session
        assert engine.request_rate_change(key, 20000)[0]
        board.drop_stop = True
        assert engine.confirm_rate_change(key)[0]
        drive(engine, clock, 1.5, 0.02, until=lambda: br.rate_change and br.rate_change.get("phase") in RC.RATE_CHANGE_FINAL_PHASES)
        rc = engine.rate_change_status(key)
        assert rc["phase"] == "failed" and rc["error_code"] == "stop_timeout", rc
        assert br.state == "stop_unconfirmed" and br.last_error
        assert len(frames(board, P.STOP)) == 3, len(frames(board, P.STOP))  # initial + 2 retries
        assert len(starts(board)) == 1, "no new START after STOP timeout"
        assert br.session.sid == old_sid and br.session.active, "local old session not falsely reported stopped"
        assert len(board.dropped) >= 1
        # late STOP ACK arrives after timeout: engine must ignore it (no new session, no START)
        late_stop = board.dropped[0][1]
        engine._feed_bytes(engine.ports[br.ports[1]], late_stop.pack(), clock.t)
        clock.tick(engine, 0.02)
        assert br.state == "stop_unconfirmed" and br.session.sid == old_sid and br.session.active
        assert br.rate_change["phase"] == "failed" and len(starts(board)) == 1
        stop_timeout = {"wire_stops": 3, "starts": 1, "state": br.state, "rc": {k: rc[k] for k in ("phase", "error_code", "old_stopped")},
                        "late_ack_ignored": True}
    finally:
        engine.shutdown()

    # ---- START timeout + late START ACK ignored; old session already stopped, state idle
    board = l1_wire(0x64, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        engine.start_capture(key, 2, False, 10000, 1)
        wait_capturing(engine, clock, br)
        old_sid = br.session.sid
        board.drop_start_acks = 1
        assert engine.request_rate_change(key, 20000)[0]
        assert engine.confirm_rate_change(key)[0]
        drive(engine, clock, 2.5, 0.02, until=lambda: br.rate_change and br.rate_change.get("phase") in RC.RATE_CHANGE_FINAL_PHASES)
        rc = engine.rate_change_status(key)
        assert rc["phase"] == "failed" and rc["error_code"] == "start_timeout", rc
        assert br.state == "idle" and (br.session is None or not br.session.active)
        assert br.session.sid == old_sid and br.session.end_at is not None
        assert rc["new_sid"] is None and rc["old_stopped"] is True
        assert len(starts(board)) == 4, len(starts(board))  # initial + rate START + 2 retries, no duplicate beyond protocol retries
        late_start = board.dropped[-1][1]
        engine._feed_bytes(engine.ports[br.ports[1]], late_start.pack(), clock.t)
        clock.tick(engine, 0.02)
        assert br.state == "idle" and (br.session is None or not br.session.active)
        assert br.session.sid == old_sid and br.rate_change["phase"] == "failed"
        assert len(starts(board)) == 4
        start_timeout = {"wire_starts": 4, "state": br.state, "session_sid": br.session.sid,
                         "old_active": br.session.active, "rc": {k: rc[k] for k in ("phase", "error_code", "new_sid", "old_stopped")},
                         "late_ack_ignored": True}
    finally:
        engine.shutdown()

    # ---- revalidation at confirm: latest INFO lowered -> no STOP; pump revalidation before wire; after-STOP revalidation -> old stopped, no START
    board = l1_wire(0x65, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        engine.start_capture(key, 2, False, 10000, 1)
        wait_capturing(engine, clock, br)
        old_sid = br.session.sid
        port = engine.ports[br.ports[1]]
        orig_info = port.info
        # request accepted against current cap, then board declares lower max_port before confirm
        assert engine.request_rate_change(key, 20000)[0]
        lowered = dataclasses.replace(orig_info, max_port=5000)
        port.info = lowered
        br.infos[port.role] = lowered
        stops0, starts0 = len(frames(board, P.STOP)), len(starts(board))
        ok, msg = engine.confirm_rate_change(key)
        assert not ok and "上限" in msg, msg
        assert engine.rate_change_status(key)["phase"] == "failed" and engine.rate_change_status(key)["error_code"] in ("over_limit", "revalidate")
        assert len(frames(board, P.STOP)) == stops0 and len(starts(board)) == starts0, "confirm revalidation failure must not send STOP/START"
        assert br.state == "capturing" and br.session.sid == old_sid and br.session.active
        # restore info; test pump revalidation of a queued START after latest declaration changes
        port.info = orig_info
        br.infos[port.role] = orig_info
        # first stop old capture
        engine.stop_capture(key)
        wait_idle(engine, clock, br)
        ok, msg = engine.start_capture(key, 2, False, 10000, 1)
        assert ok, msg
        lowered2 = dataclasses.replace(orig_info, max_port=5000)
        port.info = lowered2
        br.infos[port.role] = lowered2
        starts_before_tick = len(starts(board))
        clock.tick(engine, 0.01)  # pump revalidates before writing START on the wire
        assert len(starts(board)) == starts_before_tick, "stale START reached wire"
        assert br.state == "idle" and "上限" in br.last_error, (br.state, br.last_error)
        assert br.session is None or not br.session.active
        # restore info and capture for the after-STOP revalidation test
        port.info = orig_info
        br.infos[port.role] = orig_info
        ok, msg = engine.start_capture(key, 2, False, 10000, 1)
        assert ok, msg
        wait_capturing(engine, clock, br)
        old_sid2 = br.session.sid
        assert engine.request_rate_change(key, 20000)[0]
        orig_after = engine._after_rate_stop_ack
        calls = {"n": 0}

        def wrapped_after(b, rc, p, now):
            calls["n"] += 1
            if p.info is not None and p.info.max_port > 5000:
                low = dataclasses.replace(p.info, max_port=5000)
                p.info = low
                b.infos[p.role] = low
            return orig_after(b, rc, p, now)

        engine._after_rate_stop_ack = wrapped_after
        assert engine.confirm_rate_change(key)[0]
        drive(engine, clock, 1.0, 0.02, until=lambda: br.rate_change and br.rate_change.get("phase") in RC.RATE_CHANGE_FINAL_PHASES)
        rc = engine.rate_change_status(key)
        assert calls["n"] == 1 and rc["phase"] == "failed" and rc["error_code"] in ("revalidate", "over_limit"), rc
        assert br.state == "idle" and br.session.sid == old_sid2 and not br.session.active
        assert len(frames(board, P.STOP)) == 2, len(frames(board, P.STOP))  # old normal stop + rate stop
        # starts: initial (1) + stale queued START dropped before wire (0) + new initial (1); rate START revalidation failed (0)
        assert len([fr for fr in starts(board)]) == 2, len(starts(board))
        assert rc["old_stopped"] is True and rc["new_sid"] is None
        revalidate = {"confirm_blocked": True, "confirm_message": msg, "pump_blocked": True,
                      "after_stop_state": br.state, "after_stop_rc": {k: rc[k] for k in ("phase", "error_code", "old_stopped")},
                      "stops": len(frames(board, P.STOP)), "starts": len(starts(board))}
    finally:
        engine.shutdown()

    # ---- reconnect while pending: no STOP, pending state cleared; new connection can capture; no stale START
    board_a = l1_wire(0x66, roles=(1,))
    engine, clock, keys, recs = boot_boards(board_a)
    key, br = keys[0], recs[0]
    try:
        engine.start_capture(key, 2, False, 10000, 1)
        wait_capturing(engine, clock, br)
        old_sid = br.session.sid
        assert engine.request_rate_change(key, 20000)[0]
        owner = engine.ports[br.ports[1]]
        stops_before, starts_before = len(frames(board_a, P.STOP)), len(starts(board_a))
        engine.disconnect_port(owner.id, "unplugged")
        assert br.state in ("lost", "disconnected") and (br.session is None or not br.session.active)
        assert engine.rate_change_status(key) is None or engine.rate_change_status(key)["phase"] in RC.RATE_CHANGE_FINAL_PHASES
        ok, msg = engine.confirm_rate_change(key)
        assert not ok, msg
        assert len(frames(board_a, P.STOP)) == stops_before and len(starts(board_a)) == starts_before
        # reconnect same UID/boot: no stale pending, no automatic START
        board_b = l1_wire(0x66, roles=(1,))
        bind_clock(board_b, clock)
        engine.add_simulator(board_b)
        for _ in range(500):
            clock.tick(engine, 0.01)
            if br.info is not None and br.ports:
                break
        assert br.ports and br.state in ("idle", "capturing")
        assert not starts(board_b), "reconnect must not auto-start"
        assert not frames(board_b, P.STOP)
        assert engine.rate_change_status(key) is None or engine.rate_change_status(key)["phase"] in RC.RATE_CHANGE_FINAL_PHASES
        ok, msg = engine.confirm_rate_change(key)
        assert not ok and not starts(board_b)
        # fresh capture works on the reconnected board
        ok, msg = engine.start_capture(key, 2, False, 9876, 1)
        assert ok, msg
        wait_capturing(engine, clock, br)
        assert start_payload(frames(board_b, P.START)[-1])["mhz"] == 9876
        assert br.session.mhz_req == 9876 and br.session.active and br.session is not old_session
        reconnect = {"reconnect_starts_before_capture": 0, "new_mhz": 9876, "new_sid": br.session.sid}
    finally:
        engine.shutdown()

    # ---- in-flight cancel: STOP on wire, no new START; and in-flight cancel while START pending stops new session
    board = l1_wire(0x67, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        engine.start_capture(key, 2, False, 10000, 1)
        wait_capturing(engine, clock, br)
        old_sid = br.session.sid
        assert engine.request_rate_change(key, 20000)[0]
        assert engine.confirm_rate_change(key)[0]
        clock.tick(engine, 0.001)  # pump STOP; board ACK sits in output until next tick
        owner = engine.ports[br.ports[1]]
        assert owner.pending is not None and owner.pending.req.tag == "stop_rate"
        ok, msg = engine.cancel_rate_change(key)
        assert ok and "无法撤回" in msg, msg
        drive(engine, clock, 0.8, 0.02, until=lambda: br.rate_change and br.rate_change.get("phase") in RC.RATE_CHANGE_FINAL_PHASES)
        rc = engine.rate_change_status(key)
        assert rc["phase"] == "cancelled" and rc["error_code"] == "cancelled", rc
        assert br.state == "idle" and br.session.sid == old_sid and not br.session.active
        assert len(frames(board, P.STOP)) == 1 and len(starts(board)) == 1, (len(frames(board, P.STOP)), len(starts(board)))
        inflight_cancel = {"phase": rc["phase"], "stops": 1, "starts": 1, "old_active": False, "msg": msg}

        # in-flight cancel while START is pending: ACK success must immediately STOP the new session
        board2 = l1_wire(0x68, roles=(1,))
        engine2, clock2, keys2, recs2 = boot_boards(board2)
        k2, b2 = keys2[0], recs2[0]
        engine2.start_capture(k2, 2, False, 10000, 1)
        wait_capturing(engine2, clock2, b2)
        old_sid2 = b2.session.sid
        assert engine2.request_rate_change(k2, 20000)[0]
        assert engine2.confirm_rate_change(k2)[0]
        # drive until old stopped and rate_start is on the wire (pending) but its ACK unread
        done = False
        for _ in range(200):
            clock2.tick(engine2, 0.01)
            owner2 = engine2.ports[b2.ports[1]]
            if owner2.pending is not None and owner2.pending.req.tag == "rate_start":
                done = True
                break
        assert done, "rate_start never became pending"
        ok, msg = engine2.cancel_rate_change(k2)
        assert ok and "无法撤回" in msg, msg
        drive(engine2, clock2, 1.0, 0.02, until=lambda: b2.state == "idle" and b2.rate_change and b2.rate_change.get("phase") in RC.RATE_CHANGE_FINAL_PHASES)
        rc2 = engine2.rate_change_status(k2)
        assert rc2["phase"] == "cancelled", rc2
        assert not (b2.session and b2.session.active)
        assert len(frames(board2, P.STOP)) == 2, len(frames(board2, P.STOP))  # old stop + new session stop
        assert all(fr.sid != 0 for fr in frames(board2, P.STOP))
        inflight_start_cancel = {"phase": rc2["phase"], "stops": len(frames(board2, P.STOP)),
                                 "starts": len(starts(board2)), "active": bool(b2.session and b2.session.active),
                                 "msg": msg}
        engine2.shutdown()
    finally:
        engine.shutdown()
    return {"stop_timeout": stop_timeout, "start_timeout": start_timeout, "revalidate": revalidate,
            "reconnect": reconnect, "inflight_cancel": inflight_cancel,
            "inflight_start_cancel": inflight_start_cancel}


# ===========================================================================
# 9. Addendum: data listeners & wiring snapshot context | ZH: 监听器与接线快照
# ===========================================================================
def test_listeners_and_wiring_snapshot():
    board = l1_wire(0x69, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    td = tempfile.TemporaryDirectory(prefix="wb09_rate_listener_")
    try:
        calls = []
        bad_calls = []

        def good(b, s, codes, fr, now, wall):
            calls.append({"key": b.key, "sid": s.sid, "shape": tuple(codes.shape), "kind": fr.kind,
                          "seq": fr.seq, "now_type": type(now).__name__, "wall_type": type(wall).__name__})

        def bad(b, s, codes, fr, now, wall):
            bad_calls.append(1)
            raise RuntimeError("listener boom (must be isolated)")

        assert engine.add_data_listener(good)
        assert engine.add_data_listener(bad)
        assert not engine.add_data_listener("not callable")
        engine.start_capture(key, 2, False, 10000, 1)
        wait_capturing(engine, clock, br)
        drive(engine, clock, 0.26, 0.01)
        assert len(calls) >= 3 and len(bad_calls) >= 3, (len(calls), len(bad_calls))
        assert calls[0]["key"] == key and calls[0]["shape"] == (144,) and calls[0]["kind"] == P.DATA
        assert calls[0]["now_type"] == "float" and calls[0]["wall_type"] == "float"
        assert br.state == "capturing" and br.frames_total >= 3, "listener exception must not break capture"
        assert any("listener" in e.text or "监听" in e.text for e in engine.events)
        # listener added mid-capture receives later frames; recorder still records despite bad listener
        calls2 = []
        engine.add_data_listener(lambda *a: calls2.append(a[3].seq))
        rec_dir = Path(td.name) / "rec"
        ok, path = engine.start_recording(key, rec_dir)
        assert ok, path
        n_calls = len(calls)
        frames_before = br.frames_total
        drive(engine, clock, 0.16, 0.01)
        assert len(calls) > n_calls and calls2 and br.recorder is not None and br.recorder.n > 0
        assert br.frames_total > frames_before
        # remove listeners: no more calls; capture continues
        assert engine.remove_data_listener(bad) and engine.remove_data_listener(good)
        assert not engine.remove_data_listener(good)
        n_after_remove = len(calls)
        drive(engine, clock, 0.1, 0.01)
        assert len(calls) == n_after_remove and br.state == "capturing"
        # empty-listener fast path already used before adding; capture still healthy
        engine.stop_recording(key)
        engine.stop_capture(key)
        wait_idle(engine, clock, br)
        # ---- wiring snapshot in recording context (deep-copied, JSON-safe); existing keys unchanged
        engine.start_capture(key, 2, False, 10000, 1)
        wait_capturing(engine, clock, br)
        wiring = {"version": 1, "preset_id": "asymmetric-demo", "rows": [[0, 1], [2, 3]], "cols": [[4, 5]]}
        br.wiring_active = wiring
        ctx = engine._recording_context(br, br.session)
        assert "wiring" in ctx and ctx["wiring"] == wiring and ctx["wiring"] is not wiring
        ctx["wiring"]["rows"][0][0] = 999
        br.wiring_active["cols"][0][0] = 888
        assert ctx["wiring"]["rows"] == [[999, 1], [2, 3]], ctx["wiring"]
        fresh = engine._recording_context(br, br.session)
        assert fresh["wiring"]["cols"] == [[888, 5]]
        assert fresh["session"]["mhz_req"] == 10000 and fresh["session"]["mhz_ack"] == 10000
        assert fresh["board"]["key"] == br.key and fresh["app_version"] == APP_VERSION
        # start recording with wiring active; manifest either persists the frozen snapshot (lead recorder patch) or leaves it for later integration
        br.wiring_active = {"version": 1, "preset_id": "frozen", "rows": [[0, 2]], "cols": [[1, 3]]}
        rec_dir2 = Path(td.name) / "rec_wiring"
        ok, path = engine.start_recording(key, rec_dir2)
        assert ok, path
        br.wiring_active["rows"][0][0] = 77
        drive(engine, clock, 0.08, 0.01)
        engine.stop_recording(key)
        manifest = json.loads((rec_dir2 / "manifest.json").read_text(encoding="utf-8"))
        if "wiring" in manifest:
            assert manifest["wiring"]["rows"] == [[0, 2]] and manifest["wiring"]["preset_id"] == "frozen", manifest["wiring"]
        engine.stop_capture(key)
        wait_idle(engine, clock, br)
        return {"listener_calls": len(calls), "bad_listener_calls": len(bad_calls),
                "listener_isolated": True, "wiring_context_deepcopy": True,
                "manifest_has_wiring": "wiring" in manifest,
                "wiring_note": "recorder.py persists wiring only after lead integration patch" if "wiring" not in manifest else "persisted"}
    finally:
        engine.shutdown()
        td.cleanup()


# ===========================================================================
# 10. Editor: input, paste, keyboard, preview, wheel, dropdown | ZH: 编辑器输入/键盘/预览
# ===========================================================================
def _paste(ed: RateEditor, text: str, *, enter: bool = False):
    ed.edit.setFocus()
    ed.edit.selectAll()
    if text:
        QApplication.clipboard().setText(str(text))
        QTest.keyClick(ed.edit, Qt.Key_V, Qt.ControlModifier)
    else:
        QTest.keyClick(ed.edit, Qt.Key_Backspace)
    pump(0.04)
    if enter:
        QTest.keyClick(ed.edit, Qt.Key_Return)
        pump(0.04)


def _visible_child_overflow(editor: RateEditor):
    "ZH: 返回可见子控件超出编辑器水平边界的列表。 EN: List visible children whose horizontal extent exceeds the editor bounds."
    bad = []
    for name in ("title_label", "combo", "unit_label", "adjust_btn", "error_label", "over_label",
                 "use_cap_btn", "state_label", "range_label", "preview_label", "timer_toggle",
                 "neighbor_label", "neighbor_box", "ack_label"):
        w = getattr(editor, name, None)
        if w is None or not w.isVisible():
            continue
        pos = w.mapTo(editor, QPoint(0, 0))
        if pos.x() < -2 or pos.x() + w.width() > editor.width() + 3:
            bad.append((name, pos.x(), w.width(), editor.width()))
    for b in editor._neighbor_buttons:
        if not b.isVisible():
            continue
        pos = b.mapTo(editor, QPoint(0, 0))
        if pos.x() < -2 or pos.x() + b.width() > editor.width() + 3:
            bad.append(("neighbor_button", pos.x(), b.width(), editor.width()))
    return bad


def test_editor_input_validation_keyboard_and_preview():
    board = l1_wire(0x71, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    ed = RateEditor()
    signals = {"confirmed": [], "validity": [], "adjust": []}
    ed.confirmed.connect(lambda v: signals["confirmed"].append(int(v)))
    ed.validityChanged.connect(lambda ok, code: signals["validity"].append((bool(ok), str(code))))
    ed.rateChangeRequested.connect(lambda v: signals["adjust"].append(int(v)))
    try:
        ed.resize(320, 520)
        ed.show()
        pump(0.08)
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.08)
        assert ed.current_text() == "10", ed.current_text()
        assert ed.is_valid() and ed.can_start() and ed.confirmed_mhz() == 10000
        assert "范围" in ed.range_label.text() and "限制来源" in ed.range_label.text() and "每帧约" in ed.range_label.text(), ed.range_label.text()
        assert "100 ms" in ed.range_label.text(), ed.range_label.text()
        items = [(ed.combo.itemText(i), ed.combo.itemData(i)) for i in range(ed.combo.count())]
        assert any(d == 520833 and "当前上限" in t for t, d in items), items
        assert any(d == 10000 for t, d in items) and any(d == 500000 for t, d in items)
        assert not any(d == 1000000 for t, d in items), "1000 Hz is above 520.833 Hz cap"
        # sim default: passthrough preview, toggle visible for optional L1 model preview
        assert "模拟板" in ed.preview_label.text() and "123" not in ed.preview_label.text(), ed.preview_label.text()
        assert ed.timer_toggle.isVisible() and not ed.timer_toggle.isChecked()
        # paste 123.456 (select all + Ctrl+V), valid live, not yet confirmed
        _paste(ed, "123.456")
        assert ed.current_text() == "123.456" and ed.is_valid() and ed.can_start()
        assert ed.confirmed_mhz() == 10000, "paste must not confirm without Enter"
        assert signals["confirmed"] == [], signals["confirmed"]
        assert any(ok and code == "" for ok, code in signals["validity"])
        # Enter confirms only; no engine START/STOP command
        starts_before = len(starts(board))
        QTest.keyClick(ed.edit, Qt.Key_Return)
        pump(0.05)
        assert ed.confirmed_mhz() == 123456 and signals["confirmed"][-1] == 123456
        assert len(starts(board)) == starts_before and br.state == "idle", "Enter must never start capture"
        assert "123.456" in ed.preview_label.text() and "模拟板" in ed.preview_label.text()
        # optional simulated L1 timer preview (80 us x 24, firmware 1.2.0) + neighbors
        ed.timer_toggle.setChecked(True)
        pump(0.06)
        pv = ed.preview_label.text()
        assert "122.549" in pv and "80 µs" in pv and "24" in pv and "1.2.0" in pv and "模拟" in pv, pv
        neigh = [b.text() for b in ed._neighbor_buttons]
        assert neigh == ["125 Hz", "123.762 Hz", "121.359 Hz", "120.192 Hz"], neigh
        assert ed.neighbor_box.isVisible() and ed.neighbor_label.isVisible()
        # one-click neighbor: sets text, confirms, emits confirmed, still no capture command
        target = next(b for b in ed._neighbor_buttons if b.text() == "123.762 Hz")
        QTest.mouseClick(target, Qt.LeftButton)
        pump(0.06)
        assert ed.current_text() == "123.762" and ed.confirmed_mhz() == 123762 and signals["confirmed"][-1] == 123762
        assert len(starts(board)) == starts_before
        assert "123.762" in ed.preview_label.text()
        # wheel over combo and edit must never change value or emit confirmed
        conf_before = list(signals["confirmed"])
        QApplication.clipboard().setText("123.456")
        _paste(ed, "123.456", enter=True)
        conf_before = list(signals["confirmed"])
        wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        QApplication.sendEvent(ed.combo, wheel)
        QApplication.sendEvent(ed.edit, wheel)
        pump(0.05)
        assert ed.current_text() == "123.456" and ed.confirmed_mhz() == 123456
        assert signals["confirmed"] == conf_before, "wheel must not confirm or change"
        # keyboard stepping: Up/Down +1 Hz, Shift +-10, Ctrl +-0.1; clamped to capability
        steps = []
        _paste(ed, "10", enter=True)
        for key_, mods, expect in (
            (Qt.Key_Up, Qt.NoModifier, "11"),
            (Qt.Key_Up, Qt.ShiftModifier, "21"),
            (Qt.Key_Up, Qt.ControlModifier, "21.1"),
            (Qt.Key_Down, Qt.ControlModifier, "21"),
            (Qt.Key_Down, Qt.ShiftModifier, "11"),
            (Qt.Key_Down, Qt.NoModifier, "10"),
        ):
            QTest.keyClick(ed.edit, key_, mods)
            pump(0.04)
            steps.append(ed.current_text())
            assert ed.current_text() == expect, (key_, mods, ed.current_text(), expect)
        assert signals["confirmed"][-1] == 10000
        _paste(ed, "0.1", enter=True)
        QTest.keyClick(ed.edit, Qt.Key_Down, Qt.ControlModifier)
        pump(0.04)
        assert ed.current_text() == "0.001" and ed.confirmed_mhz() == 1, ed.current_text()
        QTest.keyClick(ed.edit, Qt.Key_Down, Qt.ControlModifier)
        pump(0.04)
        assert ed.current_text() == "0.001", "must clamp at 0.001 Hz protocol resolution"
        _paste(ed, "520.833", enter=True)
        QTest.keyClick(ed.edit, Qt.Key_Up, Qt.NoModifier)
        pump(0.04)
        assert ed.current_text() == "520.833" and ed.confirmed_mhz() == 520833, "must clamp at capability cap"
        # dropdown selection (real popup click) applies the cap item and confirms
        ed.combo.showPopup()
        pump(0.08)
        view = ed.combo.view()
        model = ed.combo.model()
        idx = next(i for i in range(model.rowCount()) if "当前上限" in str(model.index(i, 0).data()))
        rect = view.visualRect(model.index(idx, 0))
        QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
        pump(0.08)
        try:
            ed.combo.hidePopup()
        except Exception:
            pass
        assert ed.current_text() == "520.833", ed.current_text()
        # invalid text cases: live inline error, start disabled, no commands, confirmed unchanged
        bad_cases = [("", "empty"), ("-1", "negative"), ("0", "zero"), ("nan", "nonfinite"),
                     ("inf", "nonfinite"), ("1e3", "exponent"), ("1,000", "ambiguous_thousands"),
                     ("1 000", "ambiguous_thousands"), ("123.4567", "over_precision")]
        for text, code in bad_cases:
            _paste(ed, text)
            assert ed.validation_code() == code, (text, ed.validation_code(), code)
            assert not ed.is_valid() and not ed.can_start(), text
            assert ed.error_label.text() and ed.error_label.isVisible(), (text, ed.error_label.text())
            ok, mhz, msg = ed.start_value()
            assert not ok and msg, (text, ok, mhz, msg)
            assert ed.confirmed_mhz() == 520833, "invalid text must not overwrite confirmed preference value"
        assert len(starts(board)) == starts_before, "editor validation must never send START"
        assert not frames(board, P.STOP)
        # recovers from invalid input
        _paste(ed, "333.3", enter=True)
        assert ed.is_valid() and ed.error_label.isHidden() and ed.current_text() == "333.3" and ed.confirmed_mhz() == 333300
        return {"initial": "10", "range": ed.range_label.text(),
                "l1_preview": pv,
                "neighbors": neigh, "steps": steps,
                "invalid_cases": len(bad_cases), "confirmed_events": len(signals["confirmed"]),
                "wheel_noop": True, "enter_no_start": True}
    finally:
        ed.close()
        engine.shutdown()


# ===========================================================================
# 11. Editor: over-limit, zero cap, single retention, context restore | ZH: 超限/零上限/单次/恢复
# ===========================================================================
def test_editor_over_limit_single_zero_and_restore():
    uid = "AB" * 12
    k1 = RC.preference_key(source="sim", model=1, uid_hex=uid, role=1, mode=2, direction=1)
    k2 = RC.preference_key(source="sim", model=1, uid_hex=uid, role=2, mode=2, direction=1)
    k3 = RC.preference_key(source="sim", model=1, uid_hex="CD" * 12, role=1, mode=2, direction=1)
    prefs = RC.RatePreferences()
    prefs.remember_success(k1, None, 123456)
    prefs.remember_success(k2, None, 7500)
    cap_usb1 = RC.evaluate_capability(info=fake_info(), mode=2, direction=1, source="sim", role=1)
    cap_usb2 = RC.evaluate_capability(info=fake_info(role=2, max_port=10000, caps=3), mode=2, direction=1,
                                      source="sim", role=2)
    ed = RateEditor(prefs=prefs)
    ed.resize(300, 480)
    ed.show()
    pump(0.06)
    signals = []
    ed.confirmed.connect(lambda v: signals.append(int(v)))
    try:
        # restore USB1 pref; switch to USB2 pref; switch back; no pref -> first-use default 10 (never inherit USB1 123.456)
        ed.set_context(stable_key=k1, session_key="session|a|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb1)
        pump(0.04)
        assert ed.current_text() == "123.456" and ed.is_valid(), ed.current_text()
        ed.set_context(stable_key=k2, session_key="session|a|2|2|1", prefs=prefs)
        ed.set_capability(cap_usb2)
        pump(0.04)
        assert ed.current_text() == "7.5" and ed.is_valid(), ed.current_text()
        ed.set_context(stable_key=k1, session_key="session|a|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb1)
        pump(0.04)
        assert ed.current_text() == "123.456"
        ed.set_context(stable_key=k3, session_key="session|b|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb2)
        pump(0.04)
        assert ed.current_text() == "10", "unseen board/port must get first-use 10 Hz, not inherit"
        # session-only preference (no stable key) never serializes; restores within session
        ed.set_context(stable_key=None, session_key="session|noid|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb1)
        pump(0.04)
        _paste(ed, "12.5", enter=True)
        prefs.remember_success(None, "session|noid|1|2|1", 12500, ack_mhz=12500)
        ed.set_context(stable_key=k1, session_key="session|a|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb1)
        ed.set_context(stable_key=None, session_key="session|noid|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb1)
        pump(0.04)
        assert ed.current_text() == "12.5", ed.current_text()
        assert "session|" not in prefs.to_json()
        assert RC.RatePreferences.from_dict(prefs.to_dict()).lookup(None, "session|noid|1|2|1") is None
        # back to USB1 pref and test over-limit state: value preserved, error + "改用 X Hz" button
        ed.set_context(stable_key=k1, session_key="session|a|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb1)
        pump(0.04)
        _paste(ed, "500", enter=True)
        assert ed.is_valid() and ed.confirmed_mhz() == 500000
        cap_small = cap_replace(cap_usb1, limit_mhz=10000, mode_limit_mhz=10000, limit_source="max_port")
        ed.set_capability(cap_small)
        pump(0.05)
        assert ed.current_text() == "500", "over-limit value must be preserved, never silently lowered"
        assert not ed.is_valid() and not ed.can_start() and ed.validation_code() == "over_limit"
        assert ed.error_label.text() == "超过当前上限" and ed.error_label.isVisible()
        assert "当前值 500 Hz 超过当前上限 10 Hz" == ed.over_label.text() and ed.over_label.isVisible()
        assert ed.use_cap_btn.isVisible() and ed.use_cap_btn.text() == "改用 10 Hz"
        ok, mhz, msg = ed.start_value()
        assert not ok and mhz is None and "超过" in msg, (ok, mhz, msg)
        assert "范围 0.001–10 Hz" in ed.range_label.text() and "每帧约 100 ms" in ed.range_label.text()
        before = len(signals)
        QTest.mouseClick(ed.use_cap_btn, Qt.LeftButton)
        pump(0.05)
        assert ed.current_text() == "10" and ed.is_valid() and ed.confirmed_mhz() == 10000 and signals[-1] == 10000
        assert ed.use_cap_btn.isHidden() and ed.over_label.isHidden() and ed.error_label.isHidden()
        # zero cap: forbids continuous, preserves value, no positive fallback / no "改用 0 Hz"
        cap_zero = cap_replace(cap_usb1, continuous_ok=False, limit_mhz=0, limit_source="max_acq",
                               mode_limit_mhz=0, status="zero_limit", reason_key="ui.rate.reason.zero_limit",
                               params={"source": "max_acq"}, ok=False)
        ed.set_capability(cap_zero)
        pump(0.05)
        assert ed.current_text() == "10", "zero cap preserves the previous value for inspection"
        assert not ed.combo.isEnabled() and not ed.is_valid() and not ed.can_start()
        assert ed.error_label.isHidden() and ed.state_label.isVisible()
        assert "连续采集上限为 0" in ed.state_label.text() and ed.state_label.isVisible(), ed.state_label.text()
        assert ed.use_cap_btn.isHidden() and ed.over_label.isHidden()
        assert "连续采集上限为 0 Hz" in ed.range_label.text(), ed.range_label.text()
        ok, mhz, msg = ed.start_value()
        assert not ok and "0" in msg, (ok, mhz, msg)
        # fresh context with zero cap: empty text, no invented positive default
        ed.set_context(stable_key="sim|1|" + "EF" * 12 + "|1|2|1", session_key="session|zero|1|2|1", prefs=prefs)
        ed.set_capability(cap_zero)
        pump(0.05)
        assert ed.current_text() == "" and not ed.can_start() and ed.parsed_mhz() is None
        # single: disabled/grey, retains continuous value, command value 0, no overwrite by single session
        ed.set_context(stable_key=k1, session_key="session|a|1|2|1", prefs=prefs)
        ed.set_capability(cap_usb1)
        pump(0.04)
        _paste(ed, "123.456", enter=True)
        ed.set_single(True)
        pump(0.05)
        assert ed.current_text() == "123.456" and not ed.combo.isEnabled()
        assert ed.is_valid() and ed.can_start() and ed.is_valid()
        assert "连续值 123.456 Hz" in ed.state_label.text() and ed.state_label.isVisible(), ed.state_label.text()
        assert ed.error_label.isHidden() and ed.use_cap_btn.isHidden()
        ok, mhz, msg = ed.start_value(single=True)
        assert ok and mhz == 0 and msg == "", (ok, mhz, msg)
        # single session status must not overwrite continuous text with 0
        ed.set_session({"sid": 9, "session_present": True, "session_active": True, "single": True,
                        "mhz_req": 0, "mhz_ack": 0, "mhz_req_text": "0", "mhz_ack_text": "—",
                        "waiting_ack": False, "pending_mhz": None, "pending_mhz_text": "—",
                        "state": "capturing", "rate_change": None}, capturing=True)
        pump(0.05)
        assert ed.current_text() == "123.456", "single session must not replace retained continuous value"
        assert "单次读取" in ed.ack_label.text() and "123.456" in ed.ack_label.text(), ed.ack_label.text()
        ed.set_single(False)
        pump(0.04)
        assert ed.combo.isEnabled() and ed.current_text() == "123.456" and ed.is_valid()
        # single unsupported capability: greyed, reason, cannot start
        cap_no_single = cap_replace(cap_usb1, single_ok=False, ok=True, status="ok", reason_key="")
        ed.set_capability(cap_no_single)
        ed.set_single(True)
        pump(0.05)
        assert not ed.can_start()
        ok, mhz, msg = ed.start_value(single=True)
        assert not ok and "单次" in msg, (ok, mhz, msg)
        assert "单次" in ed.state_label.text()
        ed.set_single(False)
        return {"restore": {"usb1": "123.456", "usb2": "7.5", "default": "10"},
                "over_limit_preserved": True, "use_cap": 10000, "zero_cap_disabled": True,
                "single_retained": True, "session_only_not_persisted": True}
    finally:
        ed.close()


# ===========================================================================
# 12. Editor + engine: ACK waiting/confirm, adjust flow, host-side confirm | ZH: 编辑器 ACK/调整流程
# ===========================================================================
def test_editor_ack_adjust_flow_with_engine():
    board = l1_wire(0x72, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    ed = RateEditor(prefs=engine.rate_preferences)
    requests = []
    accept = {"v": False}
    dialogs = {"declined": 0, "accepted": 0}

    def on_adjust(mhz):
        requests.append(int(mhz))
        if not accept["v"]:
            dialogs["declined"] += 1
            return
        dialogs["accepted"] += 1
        ok, msg = engine.request_rate_change(key, int(mhz))
        assert ok, msg
        ok, msg = engine.confirm_rate_change(key)
        assert ok, msg

    ed.rateChangeRequested.connect(on_adjust)
    try:
        ed.resize(320, 560)
        ed.show()
        pump(0.08)
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.06)
        _paste(ed, "123.456", enter=True)
        assert ed.confirmed_mhz() == 123456
        ok, mhz, msg = ed.start_value()
        assert ok and mhz == 123456, (ok, mhz, msg)
        # host starts capture only after its own explicit start action; editor never sent anything
        assert not starts(board)
        assert engine.start_capture(key, 2, False, mhz, 1)[0]
        # waiting for ACK: editor shows waiting, not a confirmed value
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.04)
        assert "等待板端确认" in ed.ack_label.text() and "123.456" in ed.ack_label.text(), ed.ack_label.text()
        assert ed.current_text() == "123.456"
        assert ed.adjust_btn.isHidden()
        # ACK + first frame
        wait_capturing(engine, clock, br)
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.05)
        assert ed.ack_label.text() == "请求 123.456 → 板端确认 123.456 Hz", ed.ack_label.text()
        assert ed.adjust_btn.isVisible() and not ed.adjust_btn.isEnabled()
        assert ed.current_text() == "123.456"
        # edit pending value while capturing -> pending hint + enabled adjust; no engine commands until host confirm
        _paste(ed, "250")
        pump(0.05)
        assert "待应用：250 Hz" in ed.state_label.text(), ed.state_label.text()
        assert ed.adjust_btn.isVisible() and ed.adjust_btn.isEnabled()
        n_starts, n_stops = len(starts(board)), len(frames(board, P.STOP))
        QTest.mouseClick(ed.adjust_btn, Qt.LeftButton)
        pump(0.06)
        assert requests[-1] == 250000 and dialogs["declined"] == 1 and dialogs["accepted"] == 0
        # user declined: no STOP/START, capture continues unchanged
        assert len(starts(board)) == n_starts and len(frames(board, P.STOP)) == n_stops
        assert br.state == "capturing" and br.session.mhz_req == 123456 and br.session.active
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.05)
        assert ed.adjust_btn.isEnabled() and ed.current_text() == "250"
        # user accepts: host calls engine.request + confirm; STOP -> ACK -> START -> new sid
        accept["v"] = True
        QTest.mouseClick(ed.adjust_btn, Qt.LeftButton)
        pump(0.05)
        assert requests[-1] == 250000 and dialogs["accepted"] == 1
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.04)
        assert "正在停止" in ed.state_label.text() or "正在停止或换速" in ed.state_label.text(), ed.state_label.text()
        assert ed.adjust_btn.isHidden() or not ed.adjust_btn.isEnabled()
        drive(engine, clock, 1.0, 0.02, until=lambda: br.rate_change and br.rate_change.get("phase") == "done")
        assert br.rate_change["phase"] == "done" and br.session.mhz_req == 250000 and br.session.mhz_ack == 250000
        assert len(frames(board, P.STOP)) == n_stops + 1 and len(starts(board)) == n_starts + 1
        ed.sync_from_engine(engine, key, mode=2, direction=1, single=False, enabled=True)
        pump(0.06)
        assert ed.current_text() == "250", ed.current_text()
        assert ed.ack_label.text() == "请求 250 → 板端确认 250 Hz", ed.ack_label.text()
        assert "已按 250 Hz 重新开始" in ed.state_label.text(), ed.state_label.text()
        assert ed.adjust_btn.isVisible() and not ed.adjust_btn.isEnabled()  # same as current request
        # no duplicate start/stop, old session closed, new segment
        assert len(frames(board, P.STOP)) == n_stops + 1 and len(starts(board)) == n_starts + 1
        assert len(engine.timeline_segments(key)) == 2
        # quantized ACK display (manual session snapshot): text stays requested, ACK shows 122.549
        ed2 = RateEditor(prefs=RC.RatePreferences())
        ed2.show()
        ed2.set_context(stable_key=engine.rate_preference_context(key, 2, 1)["stable_key"],
                        session_key=engine.rate_preference_context(key, 2, 1)["session_key"],
                        prefs=RC.RatePreferences())
        ed2.set_capability(engine.rate_capability(key, 2, 1))
        ed2.set_session({"sid": 77, "session_present": True, "session_active": True, "single": False,
                         "mhz_req": 123456, "mhz_ack": 122549, "mhz_req_text": "123.456",
                         "mhz_ack_text": "122.549", "waiting_ack": False, "pending_mhz": None,
                         "pending_mhz_text": "—", "state": "capturing", "rate_change": None}, capturing=True)
        pump(0.05)
        assert ed2.current_text() == "123.456" and ed2.confirmed_mhz() == 123456
        assert ed2.ack_label.text() == "请求 123.456 → 板端确认 122.549 Hz", ed2.ack_label.text()
        ed2.close()
        return {"waiting_ack_text": "等待板端确认", "ack_text": ed.ack_label.text(),
                "requests": requests, "dialogs": dialogs, "stops": len(frames(board, P.STOP)),
                "starts": len(starts(board)), "segments": len(engine.timeline_segments(key)),
                "quantized_ack_label": "请求 123.456 → 板端确认 122.549 Hz"}
    finally:
        ed.close()
        engine.shutdown()


# ===========================================================================
# 13. Editor theme/language/font/narrow geometry & screenshots | ZH: 主题/双语/字号/窄窗截图
# ===========================================================================
class _EditorHost(QFrame):
    "ZH: 模拟主窗口侧栏的独立宿主（仅测试/截图；不修改 mainwindow）。 EN: Standalone host mimicking the main-window sidebar (tests/screenshots only; never edits mainwindow)."

    def __init__(self, lang="zh-CN", theme_id="lavender", font_pct=100, size=(360, 620), narrow=False):
        super().__init__()
        self.setObjectName("work")
        self.lang = lang
        self.theme_id = theme_id
        self.font_pct = font_pct
        self.narrow = narrow
        self.setWindowTitle("ArrayReader 09 RateEditor evidence")
        I18N.set_language(lang)
        themes = TH.load_all()
        self.themes = themes
        data = TH.resolve(theme_id, themes)
        self.colors = dict(data.get("colors", {}))
        self.kind = str(data.get("kind", ""))
        zh = lang == "zh-CN"
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.side = QFrame()
        self.side.setObjectName("sidePanel")
        side_w = 276 if narrow else int(size[0])
        if narrow:
            self.side.setFixedWidth(side_w)
        self.side.setStyleSheet("QFrame#sidePanel{background:%s;border-right:1px solid %s;}"
                                % (self.colors.get("panel", "#ffffff"), self.colors.get("border", "#cccccc")))
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(5)
        self.heading = QLabel("采集设置" if zh else "Acquisition settings")
        self.heading.setStyleSheet("font-weight:600;color:%s;background:transparent;" % self.colors.get("text", "#222222"))
        sl.addWidget(self.heading)
        self.board_line = QLabel("模拟 L1 V1-mini #2F7A · USB1 · 模拟" if zh else "Simulated L1 V1-mini #2F7A · USB1 · Simulator")
        self.board_line.setWordWrap(True)
        self.board_line.setStyleSheet("color:%s;background:transparent;" % self.colors.get("weak", "#666666"))
        sl.addWidget(self.board_line)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:0;}")
        self.inner = QWidget()
        self.inner.setStyleSheet("background:transparent;")
        il = QVBoxLayout(self.inner)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(4)
        self.editor = RateEditor()
        il.addWidget(self.editor)
        self.heat_hint = QLabel("（模拟热图区域 / simulated heatmap area）")
        self.heat_hint.setWordWrap(True)
        self.heat_hint.setStyleSheet("color:%s;background:transparent;" % self.colors.get("weak", "#666666"))
        il.addWidget(self.heat_hint)
        il.addStretch(1)
        self.scroll.setWidget(self.inner)
        sl.addWidget(self.scroll, 1)
        outer.addWidget(self.side)
        if narrow:
            self.right = QLabel("热图 / Heatmap\n（占位 / placeholder）")
            self.right.setAlignment(Qt.AlignCenter)
            self.right.setStyleSheet("color:%s;background:%s;" % (self.colors.get("weak", "#666666"), self.colors.get("panel", "#ffffff")))
            outer.addWidget(self.right, 1)
        self.setStyleSheet(TH.stylesheet(self.colors, font_scale=font_pct))
        self.resize(*size)
        self.show()
        pump(0.1)
        self.editor.apply_theme(self.colors)
        self.editor.apply_font_scale(font_pct)
        self.editor.retranslate()
        pump(0.08)
        self.refresh_geometry()

    def refresh_geometry(self):
        APP.processEvents()
        self.layout().activate()
        pump(0.05)
        vw = max(80, int(self.scroll.viewport().width()))
        # ZH: 让滚动内容遵守视口宽度，避免 QLabel 折行 sizeHint 把编辑器撑宽。 EN: Constrain scrolling content to viewport width so word-wrapped label sizeHints cannot widen the editor.
        self.inner.setMinimumWidth(0)
        self.inner.setMaximumWidth(vw)
        self.inner.resize(vw, self.inner.height())
        APP.processEvents()
        pump(0.08)

    def grab_to(self, name: str) -> str:
        shots = Path(OUT) / "screenshots"
        shots.mkdir(parents=True, exist_ok=True)
        path = shots / name
        try:
            self.editor.edit.deselect()
        except Exception:
            pass
        self.refresh_geometry()
        self.grab().save(str(path))
        assert path.is_file() and path.stat().st_size > 500, (path, path.stat().st_size if path.exists() else 0)
        return str(path)

    def close_host(self):
        self.editor.close()
        self.close()
        pump(0.05)


def test_editor_theme_language_font_geometry_screens():
    shots = []
    # engine-backed context for authentic cap/prefs/status
    board = l1_wire(0x73, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    try:
        cap_usb1 = engine.rate_capability(key, 2, 1)
        prefs = engine.rate_preferences
        ctx = engine.rate_preference_context(key, 2, 1)
        k2 = RC.preference_key(source="sim", model=1, uid_hex=board.uid.hex().upper(), role=2, mode=2, direction=1)
        prefs.remember_success(k2, None, 500000)
        cap_usb2 = cap_replace(cap_usb1, role=2, source="sim", limit_mhz=10000, mode_limit_mhz=10000,
                               limit_source="max_port", info_max_port=10000)

        # ---- 1. zh, lavender, idle, 123.456 with optional L1 timer preview + neighbors
        host = _EditorHost("zh-CN", "lavender", 100, (360, 620))
        ed = host.editor
        ed.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
        ed.set_capability(cap_usb1)
        models = engine.rate_timer_models(key, 2)
        ed.set_timer_models(models["effective"], models["l1_preview"])
        pump(0.06)
        assert ed.title_label.text() == "整帧率" and ed.unit_label.text() == "Hz"
        _paste(ed, "123.456", enter=True)
        ed.timer_toggle.setChecked(True)
        pump(0.08)
        assert "122.549" in ed.preview_label.text() and len(ed._neighbor_buttons) == 4
        assert ed.ack_label.isHidden() and not ed.adjust_btn.isVisible()
        assert ed.is_valid() and ed.confirmed_mhz() == 123456
        shots.append({"file": host.grab_to("01_rate_zh_idle_l1_preview_123456.png"),
                      "lang": "zh-CN", "theme": "lavender", "font": 100, "size": [360, 620],
                      "overflow": _visible_child_overflow(ed)})
        assert shots[-1]["overflow"] == [], shots[-1]["overflow"]
        # language retranslation preserves value/state and updates all visible labels
        I18N.set_language("en-US")
        ed.retranslate()
        pump(0.08)
        assert ed.title_label.text() == "Frame rate" and ed.unit_label.text() == "Hz"
        assert "123.456" in ed.current_text() and ed.current_text() == "123.456"
        assert "Range" in ed.range_label.text() and "Limit source" in ed.range_label.text(), ed.range_label.text()
        assert "Simulated L1 timer-model preview" in ed.preview_label.text(), ed.preview_label.text()
        assert "Nearby achievable values" in ed.neighbor_label.text(), ed.neighbor_label.text()
        # real (non-sim) source uses the candidate-firmware wording (board ACK remains authoritative)
        real_model = RC.detect_timer_model(fake_info(), source="serial", mode=2)
        ed.set_timer_models(real_model, None)
        pump(0.06)
        assert "candidate-firmware timer model" in ed.preview_label.text(), ed.preview_label.text()
        assert "board ACK is authoritative" in ed.preview_label.text()
        assert ed.preview_label.text().startswith("L1 V1-mini candidate-firmware timer model")
        ed.set_timer_models(models["effective"], models["l1_preview"])
        I18N.set_language("zh-CN")
        ed.retranslate()
        pump(0.08)
        assert ed.title_label.text() == "整帧率" and "范围" in ed.range_label.text()
        host.close_host()

        # ---- 2. zh over-limit 500 preserved on 10 Hz cap, "改用 10 Hz" button
        host = _EditorHost("zh-CN", "lavender", 100, (340, 560))
        ed = host.editor
        ed.set_context(stable_key=k2, session_key="session|b|2|2|1", prefs=prefs)
        ed.set_capability(cap_usb2)
        pump(0.08)
        assert ed.current_text() == "500", ed.current_text()
        assert not ed.is_valid() and ed.error_label.text() == "超过当前上限"
        assert ed.use_cap_btn.isVisible() and ed.use_cap_btn.text() == "改用 10 Hz"
        assert ed.over_label.isVisible() and "超过当前上限 10 Hz" in ed.over_label.text()
        shots.append({"file": host.grab_to("02_rate_zh_over_limit_use_cap.png"),
                      "lang": "zh-CN", "theme": "lavender", "font": 100, "size": [340, 560],
                      "overflow": _visible_child_overflow(ed), "over_limit_preserved": ed.current_text()})
        assert shots[-1]["overflow"] == [], shots[-1]["overflow"]
        host.close_host()

        # ---- 3. en capturing ACK 122.549, adjust visible
        host = _EditorHost("en-US", "lavender", 100, (360, 640))
        ed = host.editor
        ed.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
        ed.set_capability(cap_usb1)
        ed.set_session({"sid": 9, "session_present": True, "session_active": True, "single": False,
                        "mhz_req": 123456, "mhz_ack": 122549, "mhz_req_text": "123.456",
                        "mhz_ack_text": "122.549", "waiting_ack": False, "pending_mhz": None,
                        "pending_mhz_text": "—", "state": "capturing", "rate_change": None}, capturing=True)
        pump(0.08)
        assert ed.current_text() == "123.456" and ed.confirmed_mhz() == 123456
        assert ed.ack_label.text() == "Requested 123.456 → board confirmed 122.549 Hz", ed.ack_label.text()
        assert ed.adjust_btn.isVisible() and not ed.adjust_btn.isEnabled()
        assert ed.title_label.text() == "Frame rate"
        shots.append({"file": host.grab_to("03_rate_en_capturing_ack_122549.png"),
                      "lang": "en-US", "theme": "lavender", "font": 100, "size": [360, 640],
                      "overflow": _visible_child_overflow(ed), "ack": ed.ack_label.text()})
        assert shots[-1]["overflow"] == [], shots[-1]["overflow"]
        host.close_host()

        # ---- 4. en narrow 520x360 host with sidebar scroll; no horizontal overflow
        host = _EditorHost("en-US", "lavender", 100, (520, 360), narrow=True)
        ed = host.editor
        ed.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
        ed.set_capability(cap_usb1)
        ed.set_timer_models(models["effective"], models["l1_preview"])
        pump(0.08)
        _paste(ed, "123.456", enter=True)
        ed.timer_toggle.setChecked(True)
        pump(0.1)
        host.refresh_geometry()
        assert host.width() == 520 and host.height() == 360 and host.narrow
        assert ed.title_label.text() == "Frame rate" and "Range" in ed.range_label.text()
        assert "122.549" in ed.preview_label.text()
        vw = int(host.scroll.viewport().width())
        assert ed.width() <= vw + 2, (ed.width(), vw)
        assert host.side.width() <= 280, host.side.width()
        overflow = _visible_child_overflow(ed)
        assert overflow == [], overflow
        assert host.scroll.horizontalScrollBar().maximum() == 0
        shots.append({"file": host.grab_to("04_rate_en_narrow_520x360.png"),
                      "lang": "en-US", "theme": "lavender", "font": 100, "size": [520, 360],
                      "editor_width": ed.width(), "viewport_width": vw, "overflow": overflow,
                      "hscroll_max": host.scroll.horizontalScrollBar().maximum()})
        host.close_host()

        # ---- 5. zh font 150% (larger fixed heights, no clipping)
        host = _EditorHost("zh-CN", "lavender", 150, (380, 800))
        ed = host.editor
        ed.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
        ed.set_capability(cap_usb1)
        ed.set_timer_models(models["effective"], models["l1_preview"])
        pump(0.08)
        _paste(ed, "123.456", enter=True)
        ed.timer_toggle.setChecked(True)
        pump(0.12)
        host.refresh_geometry()
        assert ed._font_scale == 150
        assert ed.combo.minimumHeight() >= FS.scaled_px(26, 150), (ed.combo.minimumHeight(), FS.scaled_px(26, 150))
        assert ed.adjust_btn.minimumHeight() >= FS.scaled_px(26, 150)
        assert "122.549" in ed.preview_label.text()
        overflow = _visible_child_overflow(ed)
        assert overflow == [], overflow
        shots.append({"file": host.grab_to("05_rate_zh_font150.png"),
                      "lang": "zh-CN", "theme": "lavender", "font": 150, "size": [380, 800],
                      "combo_min_height": ed.combo.minimumHeight(), "overflow": overflow})
        host.close_host()

        # ---- 6. en dark graphite capturing with L1 preview
        host = _EditorHost("en-US", "graphite", 100, (360, 660))
        ed = host.editor
        ed.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
        ed.set_capability(cap_usb1)
        ed.set_timer_models(models["effective"], models["l1_preview"])
        ed.set_session({"sid": 9, "session_present": True, "session_active": True, "single": False,
                        "mhz_req": 123456, "mhz_ack": 122549, "mhz_req_text": "123.456",
                        "mhz_ack_text": "122.549", "waiting_ack": False, "pending_mhz": None,
                        "pending_mhz_text": "—", "state": "capturing", "rate_change": None}, capturing=True)
        pump(0.08)
        ed.timer_toggle.setChecked(True)
        pump(0.1)
        host.refresh_geometry()
        assert ed.title_label.text() == "Frame rate"
        assert "122.549" in ed.preview_label.text() and ed.ack_label.text().startswith("Requested 123.456")
        assert ed.adjust_btn.isVisible()
        overflow = _visible_child_overflow(ed)
        assert overflow == [], overflow
        shots.append({"file": host.grab_to("06_rate_en_graphite_capturing_122549.png"),
                      "lang": "en-US", "theme": "graphite", "font": 100, "size": [360, 660],
                      "overflow": overflow, "ack": ed.ack_label.text()})
        host.close_host()

        # ---- 7. zh zero cap disabled / single retained evidence
        host = _EditorHost("zh-CN", "lavender", 100, (340, 500))
        ed = host.editor
        cap_zero = cap_replace(cap_usb1, continuous_ok=False, limit_mhz=0, limit_source="max_acq",
                               mode_limit_mhz=0, status="zero_limit",
                               reason_key="ui.rate.reason.zero_limit", params={"source": "max_acq"}, ok=False)
        ed.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
        ed.set_capability(cap_zero)
        pump(0.08)
        assert not ed.combo.isEnabled() and "连续采集上限为 0" in ed.state_label.text()
        shots.append({"file": host.grab_to("07_rate_zh_zero_cap_disabled.png"),
                      "lang": "zh-CN", "theme": "lavender", "font": 100, "size": [340, 500],
                      "overflow": _visible_child_overflow(ed), "state": ed.state_label.text()})
        assert shots[-1]["overflow"] == []
        host.close_host()

        host = _EditorHost("zh-CN", "lavender", 100, (340, 500))
        ed = host.editor
        ed.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
        ed.set_capability(cap_usb1)
        pump(0.05)
        _paste(ed, "123.456", enter=True)
        ed.set_single(True)
        pump(0.08)
        assert not ed.combo.isEnabled() and ed.current_text() == "123.456"
        assert "连续值 123.456 Hz" in ed.state_label.text()
        shots.append({"file": host.grab_to("08_rate_zh_single_retained.png"),
                      "lang": "zh-CN", "theme": "lavender", "font": 100, "size": [340, 500],
                      "overflow": _visible_child_overflow(ed), "state": ed.state_label.text()})
        assert shots[-1]["overflow"] == []
        host.close_host()

        # ---- all built-in themes apply cleanly to the editor; no missing ui.rate keys in either language
        all_themes = TH.load_all()
        applied = []
        ed_chk = RateEditor()
        ed_chk.show()
        for tid in TH.ordered_theme_ids(all_themes):
            colors = dict(TH.resolve(tid, all_themes).get("colors", {}))
            ed_chk.apply_theme(colors)
            assert ed_chk._colors == colors
            applied.append(tid)
        ed_chk.close()
        I18N.reset_diagnostics()
        for lang in ("zh-CN", "en-US"):
            I18N.set_language(lang)
            ed_lang = RateEditor()
            ed_lang.set_context(stable_key=ctx["stable_key"], session_key=ctx["session_key"], prefs=prefs)
            ed_lang.set_capability(cap_usb1)
            ed_lang.retranslate()
            helper = _EditorHost(lang, "lavender", 100, (340, 480))
            helper.close_host()
            ed_lang.close()
        missing = [item for item in I18N.missing_keys() if str(item[1]).startswith("ui.rate.")]
        I18N.set_language("zh-CN")
        assert not missing, missing
        return {"screenshots": shots, "themes_applied": applied, "missing_ui_rate_keys": missing,
                "sizes": [[360, 620], [340, 560], [360, 640], [520, 360], [380, 800], [360, 660], [340, 500]],
                "languages": ["zh-CN", "en-US"], "fonts": [100, 150]}
    finally:
        engine.shutdown()


def test_preferences_qsettings_roundtrip():
    """ZH: QSettings 偏好助手：成功 START 只落盘稳定键的请求值（非 ACK、非 COM、非会话键），重启后可恢复。 EN: QSettings helper: successful START persists only stable-key requested values (not ACK/COM/session), restorable after restart."""
    board = l1_wire(0x74, roles=(1,))
    engine, clock, keys, recs = boot_boards(board)
    key, br = keys[0], recs[0]
    td = tempfile.TemporaryDirectory(prefix="wb09_rate_qs_")
    try:
        qs_path = str(Path(td.name) / "settings.ini")
        qs = QSettings(qs_path, QSettings.IniFormat)
        prefs = attach_rate_preferences(engine, qs)
        assert isinstance(prefs, RC.RatePreferences)
        assert engine.rate_preferences is prefs and callable(engine.rate_preference_callback)
        engine.start_capture(key, 2, False, 123456, 1)
        wait_capturing(engine, clock, br)
        engine.stop_capture(key)
        wait_idle(engine, clock, br)
        raw = qs.value("ui/rate/preferences", "")
        assert raw, "preference callback did not write QSettings"
        doc = json.loads(raw)
        stable = engine.rate_preference_context(key, 2, 1)["stable_key"]
        assert doc["preferences"][stable] == 123456, doc
        assert doc["preferences"][stable] != 122549
        assert "COM" not in stable and "session|" not in raw
        qs.sync()
        loaded = load_rate_preferences(QSettings(qs_path, QSettings.IniFormat))
        assert loaded.lookup(stable) == 123456 and loaded.recent_values()[0] == 123456
        ed = RateEditor(prefs=loaded)
        ed.show()
        ed.set_context(stable_key=stable, session_key="session|r|1|2|1", prefs=loaded)
        ed.set_capability(engine.rate_capability(key, 2, 1))
        pump(0.05)
        assert ed.current_text() == "123.456" and ed.confirmed_mhz() == 123456, ed.current_text()
        ed.close()
        return {"qsettings_key": "ui/rate/preferences", "stable_key": stable,
                "persisted_request_mhz": doc["preferences"][stable],
                "restored_text": ed.current_text(), "recent": loaded.recent_values()}
    finally:
        engine.shutdown()
        td.cleanup()


def main():
    Path(OUT).mkdir(parents=True, exist_ok=True)
    cases = (
        ("pure_model_parse_format_capability_timer_prefs", test_pure_model),
        ("engine_l1_usb1_rates_payload_prefs", test_engine_l1_usb1_rates_and_preferences),
        ("engine_usb2_limits_and_zero_cap", test_engine_usb2_and_zero_cap),
        ("engine_sim32_fwd_rev_start_dir_payloads", test_engine_sim32_fwd_rev_and_reject),
        ("quantized_ack_display_record_csv", test_quantized_ack_record_csv),
        ("slow_rate_watchdogs_wrap_removal", test_slow_rate_watchdogs_and_removal),
        ("rate_change_dual_board_cancel_recording_segments", test_rate_change_dual_board_flow),
        ("rate_change_timeouts_late_ack_revalidate_reconnect", test_rate_change_timeouts_late_ack_revalidate_reconnect),
        ("listeners_and_wiring_snapshot", test_listeners_and_wiring_snapshot),
        ("editor_input_validation_keyboard_preview", test_editor_input_validation_keyboard_and_preview),
        ("editor_over_limit_single_zero_restore", test_editor_over_limit_single_zero_and_restore),
        ("editor_ack_adjust_flow_with_engine", test_editor_ack_adjust_flow_with_engine),
        ("editor_theme_language_font_geometry_screens", test_editor_theme_language_font_geometry_screens),
        ("preferences_qsettings_roundtrip", test_preferences_qsettings_roundtrip),
    )
    for name, fn in cases:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    screens = sorted(p.name for p in (Path(OUT) / "screenshots").glob("*.png")) if (Path(OUT) / "screenshots").exists() else []
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": APP_VERSION, "platform": os.environ.get("QT_QPA_PLATFORM", ""),
           "language": "zh-CN/en-US", "themes": ["lavender", "graphite", "all built-in applied"],
           "font_scale_percent": FONT_SCALE_USED,
           "window_logical": [[360, 620], [340, 560], [360, 640], [520, 360], [380, 800], [360, 660], [340, 500]],
           "python": sys.version.split()[0], "screenshots": screens, "results": RES}
    (Path(OUT) / "workbench09_rate_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + chr(10), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
