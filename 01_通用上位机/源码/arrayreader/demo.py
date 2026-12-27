"""Read-only interpretation of the three bundled protocol demo files.

They are synthetic conversations, never sent to a serial port.  The loader
turns them into the same session/matrix structure used for playback.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import protocol as P
from . import r16
from . import resources


@dataclass
class DemoSession:
    direction: int
    direction_name: str
    sid: int
    seq: int
    t_us: int
    codes: np.ndarray
    single: bool = True
    mode: int = 2
    start_kind: int = P.START
    extra_frames: int = 0


@dataclass
class Demo:
    path: str
    name: str
    title: str
    source: str = "demo"
    rows: int = 0
    cols: int = 0
    info: object = None
    sessions: list = field(default_factory=list)
    frame_count: int = 0
    notes: str = ""

    def session_for_direction(self, direction: int):
        for s in self.sessions:
            if s.direction == direction:
                return s
        return None

    def directions(self):
        return [s.direction_name for s in self.sessions]

    def summary(self) -> str:
        return (f"{self.title} · {self.rows}×{self.cols} · {len(self.sessions)} 个会话 · "
                f"{'/'.join(self.directions())} · 合成离线样例")


def load_demo(path) -> Demo:
    p = Path(path)
    blob = p.read_bytes()
    stream = P.Stream()
    frames = stream.feed(blob)
    if not frames:
        raise ValueError("演示文件没有完整帧")
    info = None
    last_start = None
    sid_meta = {}
    data_by_sid = {}
    session_order = []
    for f in frames:
        if f.kind == P.INFO:
            info = P.parse_info(f)
        elif f.kind in (P.START, P.START_DIR):
            last_start = f
        elif f.kind == P.ACK:
            ack = P.parse_ack(f.payload)
            if ack["original"] in (P.START, P.START_DIR) and ack["result"] == 0 and last_start is not None:
                direction = 1
                single = False
                mode = 2
                if last_start.kind == P.START_DIR:
                    vals = P.START_DIR_STRUCT.unpack(last_start.payload)
                    mode, single = vals[1], bool(vals[2])
                    direction = vals[8]
                else:
                    vals = P.START_STRUCT.unpack(last_start.payload)
                    mode, single = vals[1], bool(vals[2])
                sid_meta[f.sid] = (direction, single, mode, last_start.kind)
        elif f.kind == P.DATA:
            if info is None or f.sid not in sid_meta:
                continue
            if f.sid not in data_by_sid:
                data_by_sid[f.sid] = f
                session_order.append(f.sid)
    sessions = []
    for sid in session_order:
        f = data_by_sid[sid]
        dr, single, mode, start_kind = sid_meta[sid]
        sessions.append(DemoSession(dr, "FWD" if dr == 1 else ("REV" if dr == 2 else "?"),
                                    sid, f.seq, f.us,
                                    np.frombuffer(f.payload, dtype="<u2").copy(),
                                    single, mode, start_kind))
    if info is None:
        raise ValueError("演示文件缺少 INFO")
    name = p.name
    if name == "dialogue.bin":
        title = "L1 V1.0 单次握手 → 500 Hz 单帧 → 查询 → 停止"
        notes = "共享 V1.0 对话样例（12×12，144 点，含饱和/超量程/无效点）"
    elif "2x3" in name:
        title = "SIM 2×3 双向 · 单次 FWD + REV"
        notes = "同一逻辑矩阵的两次单次会话：FWD sid31、REV sid32"
    elif "24x40" in name:
        title = "SIM 24×40 双向 · 单次 FWD + REV"
        notes = "R1C1=4 kΩ，R24C37=9.736 kΩ，末三格为饱和/超量程/无效"
    else:
        title = name
    demo = Demo(str(p), name, title, "demo", info.rows, info.cols, info, sessions, len(frames), notes)
    return demo


def demo_paths():
    return [resources.examples_dir() / n for n in
            ("dialogue.bin", "sim_2x3_both.bin", "sim_24x40_both.bin")]


def check_demo(demo: Demo) -> dict:
    """Return facts used by UI verification and self-check (no hardware)."""
    out = {"name": demo.name, "rows": demo.rows, "cols": demo.cols,
           "sessions": len(demo.sessions), "directions": demo.directions()}
    if "24x40" in demo.name:
        s = demo.sessions[0]
        out["r1c1"] = float(r16.R16_LUT[s.codes[0]])
        out["r24c37"] = float(r16.R16_LUT[s.codes[23 * 40 + 36]])
        out["last3_quality"] = [r16.quality_of(int(x)) for x in s.codes[-3:]]
        out["direction_equal"] = bool(len(demo.sessions) == 2
                                      and np.array_equal(demo.sessions[0].codes, demo.sessions[1].codes))
    elif "2x3" in demo.name:
        out["direction_equal"] = bool(len(demo.sessions) == 2
                                      and np.array_equal(demo.sessions[0].codes, demo.sessions[1].codes))
    return out
