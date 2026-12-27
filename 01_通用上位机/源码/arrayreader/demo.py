"ZH: 三个捆绑协议演示文件的只读解释。\n\n它们是合成对话，从未发送到串行端口。  装载机\n将它们转换为用于播放的相同会话/矩阵结构。\n\nEN: Read-only interpretation of the three bundled protocol demo files.\n\nThey are synthetic conversations, never sent to a serial port.  The loader\nturns them into the same session/matrix structure used for playback."
from __future__ import annotations
from .i18n import tr as _tr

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
        return (_tr("msg.539e6bd9f5fa", _0=self.title, _1=self.rows, _2=self.cols, _3=len(self.sessions), _4='/'.join(self.directions())))


def load_demo(path) -> Demo:
    p = Path(path)
    blob = p.read_bytes()
    stream = P.Stream()
    frames = stream.feed(blob)
    if not frames:
        raise ValueError(_tr("msg.ab0c510cd9a5"))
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
        raise ValueError(_tr("msg.ff3cf5403db9"))
    name = p.name
    if name == "dialogue.bin":
        title = _tr("msg.a23008ccb0c1")
        notes = _tr("msg.d6ac08b2c7cc")
    elif "2x3" in name:
        title = _tr("msg.b4e72e16e1bc")
        notes = _tr("msg.e78a02a03a48")
    elif "24x40" in name:
        title = _tr("msg.1b65b03015b5")
        notes = _tr("msg.299da732e088")
    else:
        title = name
    demo = Demo(str(p), name, title, "demo", info.rows, info.cols, info, sessions, len(frames), notes)
    return demo


def demo_paths():
    return [resources.examples_dir() / n for n in
            ("dialogue.bin", "sim_2x3_both.bin", "sim_24x40_both.bin")]


def check_demo(demo: Demo) -> dict:
    "ZH: 返回 UI 验证和自检使用的事实（无硬件）。\n\nEN: Return facts used by UI verification and self-check (no hardware)."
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
