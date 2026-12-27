"ZH: 使用真正的 V1/V1.1 有线协议的二进制虚拟板。\n\n这些是纯协议端点，而不是 UI 动画：每个回复都会生成\n来自解码的主机字节并通过相同的帧/流编解码器作为\n物理端口。  他们从不打开串行端口，也从不接触硬件。\n\nEN: Binary virtual boards that speak the real V1/V1.1 wire protocol.\n\nThese are pure protocol endpoints, not a UI animation: every reply is generated\nfrom decoded host bytes and passes through the same Frame/Stream codec as a\nphysical port.  They never open a serial port and never touch hardware."
from __future__ import annotations

import hashlib
import math
import struct
import time
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np

from . import protocol as P
from .protocol import (ACK, ACK_BUSY, ACK_BAD_SESSION, ACK_RATE_LIMIT, ACK_UNSUPPORTED,
                       ACK_BAD_ARGUMENT, ACK_NOT_READY, ACK_FAULT,
                       ACK_STRUCT, DATA, GET_INFO, GET_STATUS, GET_TEMP, INFO, PING,
                       START, START_DIR, STOP, TEMP, TEMP_ENTRY, TEMP_HEAD, Frame,
                       Stream, TempDesc)
from . import r16

MODEL_L1 = 1
MODEL_SIM = 0xFF01
SIM_UID_24X40 = b"BIDIR-TEST" + struct.pack("<H", 64)
SIM_UID_2X3 = b"BIDIR-TEST" + struct.pack("<H", 5)
# ZH: 波场保持参考采样率 500 Hz 下的每帧相位步进，但按经过时间推进；采样率变化不会改变物理变化速率。
# EN: Keep the historical per-frame phase step at a 500 Hz reference, but advance by elapsed time so the physical rate is independent of sample rate.
WAVE_REFERENCE_INTERVAL_US = 2000.0
WAVE_PHASE_STEP = 0.035


def _uid_from_text(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()[:12]


def synth_ohms(rows: int, cols: int, index: int) -> np.ndarray:
    "ZH: 用于实时模拟的合成移动阻力场（不是测量）。\n\nEN: Synthetic moving resistance field for live simulation (not a measurement)."
    yy = np.linspace(0.0, 1.0, rows, dtype=np.float64)[:, None]
    xx = np.linspace(0.0, 1.0, cols, dtype=np.float64)[None, :]
    phase = index * WAVE_PHASE_STEP
    base = 9000.0 + 2800.0 * np.sin(2.1 * xx + phase) * np.cos(1.8 * yy - phase * 0.7)
    bump = 5200.0 * np.exp(-(((xx - (0.35 + 0.12 * math.sin(phase))) ** 2) / 0.012
                            + ((yy - (0.55 + 0.08 * math.cos(phase * 0.6))) ** 2) / 0.02))
    vals = np.clip(base + bump, 500.0, 60000.0)
    return vals


def encode_ohms_array(ohms: np.ndarray) -> np.ndarray:
    "ZH: 使用共享 R16 段表的最近代码矢量编码器。\n\nEN: Nearest-code vector encoder using the shared R16 segment table."
    ohms = np.clip(np.asarray(ohms, dtype=np.float64), 0.0, r16.MAX_OHMS)
    lut = r16.R16_LUT[:r16.MAX_CODE + 1]
    pos = np.searchsorted(lut, ohms)
    pos = np.clip(pos, 1, len(lut) - 1)
    lo = pos - 1
    choose_hi = np.abs(lut[pos] - ohms) <= np.abs(ohms - lut[lo])
    return np.where(choose_hi, pos, lo).astype(np.uint16)


def _per_role(value, roles):
    if isinstance(value, dict):
        return {int(k): int(v) for k, v in value.items()}
    return {r: int(value) for r in roles}


class VirtualPort:
    __slots__ = ("index", "role", "out", "parser")

    def __init__(self, index: int, role: int, data_len: int):
        self.index = index
        self.role = role
        self.out = bytearray()
        self.parser = Stream()
        self.parser.data_len = data_len


class VirtualBoard:
    "ZH: 一个模拟物理板在其 USB1/USB2 端口之间共享状态。\n\nEN: One simulated physical board sharing state between its USB1/USB2 ports."

    def __init__(self, *, model: int, uid: bytes, rows: int, cols: int,
                 boot: int = 123, minor: int = 1, fmt: int = 1, map_id: int = 1,
                 app_version=None, hw_revision=None, roles=(1, 2),
                 max_acq: int = 520833, max_port=520833, caps=7,
                 temp_sources=(), temp_defaults=None, bidir_info=None,
                 mode_table=None, next_sid: int = 8, name: str = "SIM",
                 pattern: str = "wave", allow_start_dir: bool = False,
                 datalen_override=None):
        self.model = model
        self.uid = bytes(uid)
        self.rows, self.cols = rows, cols
        self.boot = boot
        self.minor = minor
        self.fmt = fmt
        self.map_id = map_id
        self.app_version = app_version
        self.hw_revision = hw_revision
        self.roles = tuple(roles)
        self.name = name
        self.max_acq = max_acq
        self.max_port = _per_role(max_port, self.roles)
        self.caps = _per_role(caps, self.roles)
        self.temp_sources = tuple(temp_sources)
        self.temp_defaults = dict(temp_defaults or {})
        self.mode_table = tuple(mode_table) if mode_table else ()
        self.bidir_info = bidir_info
        self.allow_start_dir = bool(allow_start_dir)
        self.pattern = pattern
        self.data_len = int(datalen_override or 2 * rows * cols)
        self.ports = [VirtualPort(i, r, self.data_len) for i, r in enumerate(self.roles)]
        self.by_role = {p.role: p for p in self.ports}
        self._clock0 = time.monotonic()
        self.now_us = 0
        # session state | ZH: 会话状态
        self.state = "idle"
        self.owner_index = None
        self.sid = 0
        self.mode = 0
        self.direction = 0
        self.mhz = 0
        self.single = False
        self.next_sid_value = int(next_sid)
        self.next_data_us = 0
        self.last_ping_us = 0
        self.data_seq = 0
        self.acquired = 0
        self.sent = 0
        self.drop_tx = 0
        self.invalid_frame = 0
        self.adc_overrun = 0
        self.fault = 0
        self.fault_detail = 0
        self.last_stop_reason = ""
        self.stop_count = 0
        self.start_count = 0
        self.single_frames_left = 0
        self.sample_index = 0
        self._wave_origin_us = 0
        self._caches = [OrderedDict() for _ in self.ports]
        self.retired_start = [dict() for _ in self.ports]
        self._pending_ack_sid = 0
        self.temp_sample_us = {d.source_id: 0 for d in self.temp_sources}
        self.temp_value = {}
        self.temp_status = {d.source_id: 0 for d in self.temp_sources}
        for d in self.temp_sources:
            tv = self.temp_defaults.get(d.source_id)
            if tv is None:
                tv = (0, 4230 if d.kind == 1 else 2000)
            self.temp_status[d.source_id], self.temp_value[d.source_id] = tv
        self.frozen_temp = False
        # 24x40-style fixture values when requested | ZH: 根据要求提供 24x40 式夹具值
        self._fixture_codes = None
        if pattern == "24x40":
            codes = np.arange(rows * cols, dtype=np.int64)
            ohms = 4000.0 + 6.0 * codes
            arr = encode_ohms_array(ohms)
            arr[-3:] = (r16.SATURATED, r16.OVER_RANGE, r16.INVALID)
            self._fixture_codes = arr.astype(np.uint16)
        elif pattern == "2x3":
            self._fixture_codes = np.array([101, 102, 103, 201, 202, 203], dtype=np.uint16)

    # ------------------------------------------------------------------ helpers | ZH: ------------------------------------------------------------------ 帮手
    def now(self) -> int:
        return int((time.monotonic() - self._clock0) * 1_000_000)

    def port_index_for(self, role: int):
        return self.by_role[role].index

    def _info_payload_for(self, role: int) -> bytes:
        tlv = bytearray()
        tlv += P.tlv(0x90, b"\xaa\xbb")
        if self.app_version:
            tlv += P.tlv(1, self.app_version.encode("utf-8"))
        if self.hw_revision:
            tlv += P.tlv(2, self.hw_revision.encode("utf-8"))
        if self.temp_sources:
            val = bytes((1,)) + b"".join(P.TEMP_DESC.pack(d.source_id, d.kind, d.period_ms)
                                          for d in self.temp_sources)
            tlv += P.tlv(P.TEMP_TAG, val)
        if self.mode_table:
            tlv += P.tlv(3, b"".join(struct.pack("<BI", m, v) for m, v in self.mode_table))
        if self.bidir_info is not None:
            b = self.bidir_info
            tlv += P.tlv(0x10, P.BIDIR_META.pack(1, b["flags"], b["port_count"],
                                                   b["profile_id"], b["profile_rev"]))
            tlv += P.tlv(0x11, struct.pack("<%dH" % self.rows, *b["rows_pins"]))
            tlv += P.tlv(0x12, struct.pack("<%dH" % self.cols, *b["cols_pins"]))
            lim = b"".join(P.BIDIR_LIMIT.pack(m, d, mhz) for m, d, mhz in b["limits"])
            tlv += P.tlv(0x13, lim)
        return P.INFO_STRUCT.pack(self.minor, role, self.model, self.uid, self.boot,
                                  self.rows, self.cols, self.fmt, self.map_id,
                                  self.max_acq, self.max_port[role], self.caps[role]) + bytes(tlv)

    # ------------------------------------------------------------------ byte I/O | ZH: ------------------------------------------------------------------ 字节 I/O
    def feed(self, port_index: int, data: bytes, now_us: int | None = None):
        now = self.now() if now_us is None else now_us
        self.now_us = now
        vp = self.ports[port_index]
        if data:
            frames = vp.parser.feed(data)
            for fr in frames:
                self._handle(port_index, fr, now)
        self.poll(now)

    def take_output(self, port_index: int) -> bytes:
        vp = self.ports[port_index]
        if not vp.out:
            return b""
        data = bytes(vp.out)
        vp.out.clear()
        return data

    def _send(self, port_index: int, frame: Frame, now: int):
        self.ports[port_index].out += frame.pack()

    def _ack(self, port_index: int, seq: int, orig: int, result: int, mhz: int = 0,
             sid: int | None = None):
        if result == 0:
            out_sid = self.sid if sid is None else sid
        else:
            out_sid = getattr(self, "_pending_ack_sid", 0)
        return Frame(ACK, sid=out_sid, seq=seq, us=self.now_us,
                     payload=ACK_STRUCT.pack(orig, result, 0, mhz))


    # ------------------------------------------------------------------ protocol handling | ZH: ------------------------------------------------------------------ 协议处理
    def _handle(self, pi: int, fr: Frame, now: int):
        vp = self.ports[pi]
        cache = self._caches[pi]
        retired = self.retired_start[pi]
        # Duplicate request cache (same seq + same content -> replay; different -> reject) | ZH: 重复请求缓存（相同seq+相同内容->重放；不同->拒绝）
        if fr.kind in (GET_INFO, GET_STATUS, GET_TEMP, START, START_DIR, STOP, PING):
            rec = cache.get(fr.seq)
            if rec is not None:
                digest, blob = rec
                if digest == (fr.kind, fr.sid, fr.payload):
                    vp.out += blob
                    return
                # same seq, different content: reject without acting | ZH: 相同的序列，不同的内容：拒绝而不采取行动
                self._pending_ack_sid = fr.sid
                self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_BAD_ARGUMENT), now)
                return
            if fr.kind in (START, START_DIR) and fr.seq in retired:
                vp.out += retired[fr.seq]
                return
        before = len(vp.out)
        self._dispatch(pi, fr, now)
        blob = bytes(vp.out[before:])
        if fr.kind in (GET_INFO, GET_STATUS, GET_TEMP, START, START_DIR, STOP, PING):
            cache[fr.seq] = ((fr.kind, fr.sid, fr.payload), blob)
            while len(cache) > 2048:
                cache.popitem(last=False)
        if fr.kind in (START, START_DIR):
            # remember accepted start replies so an old retry can never revive capture | ZH: 记住接受的开始回复，这样旧的重试就永远不会恢复捕获
            if blob and len(blob) >= 18 and blob[3] == ACK:
                # check ACK result byte (payload starts at 16; orig at 16, result 17) | ZH: 检查 ACK 结果字节（有效负载从 16 开始；orig 从 16 开始，结果 17）
                if blob[17] == 0:
                    retired[fr.seq] = blob

    def _dispatch(self, pi: int, fr: Frame, now: int):
        vp = self.ports[pi]
        k = fr.kind
        self._pending_ack_sid = fr.sid
        if k == GET_INFO:
            self._send(pi, Frame(INFO, 0, fr.seq, now, self._info_payload_for(vp.role)), now)
        elif k == GET_STATUS:
            state_code = {"idle": 0, "continuous": 1, "single": 2, "fault": 3}.get(self.state, 0)
            owner = 0 if self.owner_index is None else self.ports[self.owner_index].role
            payload = P.STATUS_STRUCT.pack(self.boot, state_code, owner, self.mode, self.fault,
                                           self.acquired & 0xffffffff, self.sent & 0xffffffff,
                                           self.drop_tx & 0xffffffff, self.invalid_frame,
                                           self.adc_overrun, vp.parser.bad_crc,
                                           self.mhz & 0xffffffff)
            self._send(pi, Frame(P.STATUS, fr.sid, fr.seq, now, payload), now)
        elif k == GET_TEMP:
            if not self.temp_sources or self.minor < 1:
                return  # old firmware ignores unknown command | ZH: 旧固件忽略未知命令
            payload = TEMP_HEAD.pack(self.boot, len(self.temp_sources))
            for d in self.temp_sources:
                st = self.temp_status.get(d.source_id, 0)
                val = self.temp_value.get(d.source_id, 0) if st == 0 else 0
                smp = self.temp_sample_us.get(d.source_id, 0) if st == 0 else 0
                payload += TEMP_ENTRY.pack(d.source_id, st, int(val), int(smp) & 0xffffffff)
            self._send(pi, Frame(TEMP, 0, fr.seq, now, payload), now)
        elif k == START:
            self._handle_start(pi, fr, now, direction=None)
        elif k == START_DIR:
            if self.bidir_info is None:
                self._pending_ack_sid = fr.sid
                self._send(pi, self._ack(pi, fr.seq, k, ACK_UNSUPPORTED), now)
                return
            self._handle_start(pi, fr, now, direction=True)
        elif k == PING:
            self._handle_ping(pi, fr, now)
        elif k == STOP:
            self._handle_stop(pi, fr, now)
        # unknown types and DATA are ignored by the board | ZH: 未知类型和数据被主板忽略

    def _handle_start(self, pi: int, fr: Frame, now: int, direction):
        vp = self.ports[pi]
        fail_sid = fr.sid
        self._pending_ack_sid = fail_sid
        try:
            if direction is None:
                boot, mode, single, fmt, mhz = P.START_STRUCT.unpack(fr.payload)
                dr = 0
                mapid = pid = prev = None
            else:
                (boot, mode, single, fmt, mhz, mapid, pid, prev,
                 dr) = P.START_DIR_STRUCT.unpack(fr.payload)
        except struct.error:
            return
        if fr.sid != 0:
            self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_BAD_ARGUMENT), now)
            return
        if boot != self.boot:
            self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_BAD_SESSION), now)
            return
        if self.owner_index is not None:
            self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_BUSY), now)
            return
        if fmt != self.fmt:
            self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_UNSUPPORTED), now)
            return
        if direction is not None:
            b = self.bidir_info
            if (mapid != self.map_id or pid != b["profile_id"] or prev != b["profile_rev"]
                    or dr not in (1, 2) or not (b["flags"] & dr)):
                self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_UNSUPPORTED), now)
                return
        cap = self._cap_for(vp.role, mode, dr if direction is not None else None)
        if cap is None:
            self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_UNSUPPORTED), now)
            return
        caps = self.caps[vp.role]
        if single not in (0, 1):
            self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_BAD_ARGUMENT), now)
            return
        if single:
            if mhz != 0:
                self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_BAD_ARGUMENT), now)
                return
            if not (caps & 1):
                self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_UNSUPPORTED), now)
                return
        else:
            if not (caps & 2):
                self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_UNSUPPORTED), now)
                return
            if mhz == 0:
                self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_BAD_ARGUMENT), now)
                return
            if mhz > cap:
                self._send(pi, self._ack(pi, fr.seq, fr.kind, ACK_RATE_LIMIT), now)
                return
        # accept | ZH: 接受
        self.next_sid_value = (self.next_sid_value % 65535) + 1
        if self.next_sid_value == 0:
            self.next_sid_value = 1
        self.sid = self.next_sid_value
        self.owner_index = pi
        self.mode = mode
        self.single = bool(single)
        self.mhz = 0 if single else int(mhz)
        self.direction = dr if direction is not None else 0
        self.state = "single" if single else "continuous"
        self.data_seq = 0
        self.sample_index = 0
        self._wave_origin_us = now
        self.last_ping_us = now
        self.start_count += 1
        self._pending_ack_sid = self.sid
        self._send(pi, self._ack(pi, fr.seq, fr.kind, 0, self.mhz, sid=self.sid), now)
        if single:
            self.next_data_us = now + 1000
        else:
            self.next_data_us = now + max(1, int(round(1_000_000_000 / self.mhz)))

    def _cap_for(self, role: int, mode: int, direction):
        "ZH: 接口/模式速率上限； None 表示模式未开启。\n\nEN: Interface/mode rate ceiling; None means mode is not open."
        if mode != 2 and mode != 1 and mode != 3:
            return None
        if self.model == MODEL_L1 and mode != 2:
            return None
        if self.mode_table:
            lim = dict(self.mode_table).get(mode)
            if not lim:
                return None
        else:
            lim = self.max_acq if self.model == MODEL_L1 else 10000
        cap = min(self.max_acq, self.max_port[role], lim)
        if direction is not None and self.bidir_info is not None:
            b = self.bidir_info
            dl = None
            for m, d, mhz in b["limits"]:
                if m == mode and d == direction:
                    dl = mhz
            if dl is None:
                return None
            cap = min(cap, dl)
        return cap

    def _handle_ping(self, pi: int, fr: Frame, now: int):
        self._pending_ack_sid = fr.sid
        if self.owner_index == pi and self.sid == fr.sid and fr.sid != 0 and self.state in ("continuous", "single"):
            self.last_ping_us = now
            self._send(pi, self._ack(pi, fr.seq, PING, 0, 0, sid=self.sid), now)
        else:
            self._send(pi, self._ack(pi, fr.seq, PING, ACK_BAD_SESSION), now)

    def _handle_stop(self, pi: int, fr: Frame, now: int):
        self._pending_ack_sid = fr.sid
        if self.owner_index == pi and fr.sid == self.sid and fr.sid != 0:
            self.last_stop_reason = "host_stop"
            self.stop_count += 1
            self.state = "idle"
            self.owner_index = None
            self._send(pi, self._ack(pi, fr.seq, STOP, 0, 0, sid=fr.sid), now)
            self.sid = 0
            self.mode = 0
            self.mhz = 0
            self.single = False
        else:
            self._send(pi, self._ack(pi, fr.seq, STOP, ACK_BAD_SESSION), now)

    # ------------------------------------------------------------------ timing | ZH: ------------------------------------------------------------------ 时间安排
    def poll(self, now_us: int | None = None):
        now = self.now() if now_us is None else now_us
        self.now_us = now
        # temperature cache sampling (1 Hz-style decimated by declared period) | ZH: 温度缓存采样（按声明周期减少 1 Hz 式）
        for d in self.temp_sources:
            if self.temp_status.get(d.source_id, 0) != 0:
                continue
            last = self.temp_sample_us.get(d.source_id, 0)
            if now - last >= d.period_ms * 1000:
                self.temp_sample_us[d.source_id] = now
                if not getattr(self, "temp_hold", False):
                    v = self.temp_value.get(d.source_id, 0)
                    # gentle simulated drift; tests can pin the value via set_temperature | ZH: 温和的模拟漂移；测试可以通过 set_Temperature 固定该值
                    if self.pattern == "wave":
                        self.temp_value[d.source_id] = int(v)
        if self.owner_index is None or self.state == "idle":
            return
        if now - self.last_ping_us > 2_000_000:
            # heartbeat timeout: board stops on its own per protocol | ZH: 心跳超时：板根据协议自行停止
            self.last_stop_reason = "heartbeat_timeout"
            self.fault = 2 if self.fault == 0 else self.fault
            self.state = "idle"
            self.owner_index = None
            self.sid = 0
            self.mhz = 0
            self.mode = 0
            return
        if self.state == "single":
            if now >= self.next_data_us and self.single_frames_left == 0:
                self._emit_data(now)
                self.state = "idle"
                self.owner_index = None
                self.sid = 0
                self.mode = 0
                self.last_stop_reason = "single_done"
            return
        # continuous: catch up time slots, cap work per poll | ZH: 连续：赶上时间段，限制每次投票的工作量
        interval = max(1, int(round(1_000_000_000 / self.mhz)))
        n = 0
        while now >= self.next_data_us and self.state == "continuous" and n < 200:
            self._emit_data(self.next_data_us)
            self.next_data_us += interval
            n += 1
        if n == 200 and now > self.next_data_us:
            # after a huge stall, skip ahead instead of flooding | ZH: 经过一个巨大的失速后，向前跳过而不是淹没
            self.next_data_us = now + interval

    def _matrix(self, index: float) -> np.ndarray:
        if self.pattern == "24x40":
            return self._fixture_codes.copy()
        if self.pattern == "2x3":
            return self._fixture_codes.copy()
        ohms = synth_ohms(self.rows, self.cols, index)
        return encode_ohms_array(ohms)

    def _emit_data(self, at_us: int):
        pi = self.owner_index
        vp = self.ports[pi]
        # ZH: 相位索引由本次会话起点后的经过时间换算；低采样率单帧间隔更大，帧间变化量也更大。
        # EN: The phase index is elapsed time since session start; lower sample rates have larger frame intervals and therefore larger frame-to-frame changes.
        phase_index = max(0.0, (at_us - self._wave_origin_us) / WAVE_REFERENCE_INTERVAL_US)
        codes = self._matrix(phase_index)
        self.sample_index += 1
        payload = codes.astype("<u2").tobytes()
        fr = Frame(DATA, self.sid, self.data_seq, at_us & 0xFFFFFFFF, payload)
        vp.out += fr.pack()
        self.data_seq = (self.data_seq + 1) & 0xFFFFFFFF
        self.acquired += 1
        self.sent += 1
        if self.state == "single":
            self.single_frames_left = 1

    # ------------------------------------------------------------------ test helpers | ZH: ------------------------------------------------------------------ 测试助手
    def set_temperature(self, source_id: int, status: int | None = None,
                        value: int | None = None, sample_us: int | None = None):
        if status is not None:
            self.temp_status[source_id] = status
        if value is not None:
            self.temp_value[source_id] = value
        if sample_us is not None:
            self.temp_sample_us[source_id] = sample_us

    def freeze_temperature(self, frozen: bool = True):
        self.frozen_temp = frozen
        self.temp_hold = frozen

    def reset(self, boot: int | None = None, now_us: int = 0):
        "ZH: 模拟重新启动：新的启动 ID、所有会话和计数器均已清除。\n\nEN: Simulate a reboot: new boot id, all sessions and counters cleared."
        if boot is not None:
            self.boot = boot
        self.owner_index = None
        self.state = "idle"
        self.sid = 0
        self.mode = 0
        self.mhz = 0
        self.fault = 0
        self.data_seq = 0
        self.sample_index = 0
        self._wave_origin_us = 0
        for c in self._caches:
            c.clear()
        for d in self.retired_start:
            d.clear()
        self.acquired = self.sent = self.drop_tx = 0
        for vp in self.ports:
            vp.out.clear()
            vp.parser = Stream()
            vp.parser.data_len = self.data_len


# ---------------------------------------------------------------------------
# Profile constructors | ZH: 配置文件构造函数
# ---------------------------------------------------------------------------
def _profile_dict(name: str):
    from . import resources
    import json
    path = resources.examples_dir() / "profiles" / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def make_bidir(name: str = "24x40", *, uid=None, boot: int = 123,
               app_version: str | None = None, hw_revision: str | None = None,
               next_sid: int = 30, minor: int = 1, pattern: str | None = None):
    "ZH: 创建双向 SIM 板草稿（仅限型号 0xFF01）。\n\nEN: Create a draft bidirectional SIM board (model 0xFF01 only)."
    if name == "2x3":
        rows_n, cols_n, count = 2, 3, 5
        rows_pins, cols_pins = [4, 1], [3, 0, 2]
    elif name == "100x100":
        rows_n, cols_n, count = 100, 100, 200
        rows_pins = list(range(0, 200, 2))
        cols_pins = list(range(1, 200, 2))
    else:
        pd = _profile_dict(name)
        rows_pins, cols_pins = pd["rows"], pd["cols"]
        rows_n, cols_n = len(rows_pins), len(cols_pins)
        count = max(rows_pins + cols_pins) + 1
    if uid is None:
        if name == "24x40":
            uid = SIM_UID_24X40
        elif name == "2x3":
            uid = SIM_UID_2X3
        else:
            uid = _uid_from_text("SIM-" + name)
    bi = dict(flags=3, port_count=count, profile_id=11, profile_rev=7,
              rows_pins=rows_pins, cols_pins=cols_pins,
              limits=[(2, 1, 10000), (2, 2, 10000)])
    return VirtualBoard(model=MODEL_SIM, uid=uid, rows=rows_n, cols=cols_n, boot=boot,
                        minor=minor, fmt=1, map_id=9, app_version=app_version,
                        hw_revision=hw_revision, roles=(1,), max_acq=10000,
                        max_port=10000, caps=3, bidir_info=bi,
                        allow_start_dir=True, next_sid=next_sid, name="SIM-" + name,
                        pattern=pattern or name)


def make_l1(*, uid: bytes | None = None, boot: int = 123, roles=(1, 2),
            app_version: str | None = "1.2.0", hw_revision: str | None = "V1-mini",
            minor: int = 1, with_temp: bool = True, next_sid: int = 8,
            pattern: str = "wave", temp_value: int = 4230):
    "ZH: 创建模拟 L1 V1-mini。默认值是记录的信息/温度。\n\n    USB1（角色 1）：520833 mHz，上限=7。 USB2（角色 2）：10000 mHz，上限=3。\n\nEN: Create a simulated L1 V1-mini. Default is the documented info/temperature.\n\n    USB1 (role 1): 520833 mHz, caps=7. USB2 (role 2): 10000 mHz, caps=3."
    if uid is None:
        uid = _uid_from_text("L1-A")
    src = [TempDesc(1, 1, 1000)] if with_temp else []
    return VirtualBoard(model=MODEL_L1, uid=uid, rows=12, cols=12, boot=boot,
                        minor=minor, fmt=1, map_id=1, app_version=app_version,
                        hw_revision=hw_revision, roles=tuple(roles), max_acq=520833,
                        max_port={1: 520833, 2: 10000}, caps={1: 7, 2: 3},
                        temp_sources=src, temp_defaults={1: (0, temp_value)} if src else None,
                        next_sid=next_sid, name="L1 V1-mini", pattern=pattern)
