"""Host-side implementation of the V1.0 byte protocol plus the documented
V1.1 draft extensions (temperature TLV 0x20, START_DIR and direction TLVs).

The shared baseline in 02_通信与协议 is read-only.  All wire frames generated
by this module use the same framing, little-endian fields and CRC-16/CCITT-FALSE
as check_v1.py / check_temperature.py / check_bidirectional.py.
"""
from __future__ import annotations

import binascii
import struct
from dataclasses import dataclass, field
from typing import Optional

from .semver import SemVer, parse_semver

MAGIC = b"\xa5\x5a"
MAJOR = 1
HEADER = struct.Struct("<2sBBHHII")         # 16 bytes
CRC = struct.Struct("<H")
INFO_STRUCT = struct.Struct("<BBH12sIHHHHIII")  # 40 bytes
START_STRUCT = struct.Struct("<IBBHI")       # 12 bytes
ACK_STRUCT = struct.Struct("<BBHI")          # 8 bytes
STATUS_STRUCT = struct.Struct("<IBBBBIIIIIII")  # 36 bytes
START_DIR_STRUCT = struct.Struct("<IBBHIHHIB3x")  # 24 bytes
TEMP_HEAD = struct.Struct("<IB")             # 5 bytes
TEMP_ENTRY = struct.Struct("<BBhI")          # 8 bytes
BIDIR_META = struct.Struct("<BBHHI")         # 10 bytes
BIDIR_LIMIT = struct.Struct("<BBI")          # 6 bytes
TEMP_DESC = struct.Struct("<BBH")            # 4 bytes
VERSION_TAG = 1
HARDWARE_TAG = 2
MODE_TABLE_TAG = 3
TEMP_TAG = 0x20
BIDIR_META_TAG = 0x10
BIDIR_ROWS_TAG = 0x11
BIDIR_COLS_TAG = 0x12
BIDIR_LIMIT_TAG = 0x13

# Host -> board
GET_INFO = 0x01
START = 0x02
STOP = 0x03
PING = 0x04
GET_STATUS = 0x05
START_DIR = 0x06
GET_TEMP = 0x07
# Board -> host
DATA = 0x40
ACK = 0x80
INFO = 0x81
STATUS = 0x85
TEMP = 0x87

FIXED_PAYLOAD = {
    GET_INFO: 0, START: START_STRUCT.size, STOP: 0, PING: 0, GET_STATUS: 0,
    START_DIR: START_DIR_STRUCT.size, GET_TEMP: 0,
    ACK: ACK_STRUCT.size, STATUS: STATUS_STRUCT.size,
}
TYPE_NAMES = {
    GET_INFO: "GET_INFO", START: "START", STOP: "STOP", PING: "PING",
    GET_STATUS: "GET_STATUS", START_DIR: "START_DIR", GET_TEMP: "GET_TEMP",
    DATA: "DATA", ACK: "ACK", INFO: "INFO", STATUS: "STATUS", TEMP: "TEMP",
}

# ACK result codes
ACK_OK, ACK_BUSY, ACK_BAD_SESSION, ACK_RATE_LIMIT, ACK_UNSUPPORTED = 0, 1, 2, 3, 4
ACK_NOT_READY, ACK_BAD_ARGUMENT, ACK_FAULT = 5, 6, 7
ACK_TEXT = {
    0: "成功", 1: "忙：另一会话占用", 2: "会话或启动标识不匹配",
    3: "速率超限", 4: "不支持的模式、格式或命令", 5: "设备尚未就绪",
    6: "参数非法", 7: "设备故障",
}

MODE_B, MODE_P2, MODE_F = 1, 2, 3
MODE_NAMES = {1: "B", 2: "P2", 3: "F", 0: "—"}
DIR_FWD, DIR_REV = 1, 2
DIR_NAMES = {1: "FWD", 2: "REV"}
DIR_CN = {"FWD": "行发列收", "REV": "列发行收"}
ROLE_USB, ROLE_UART = 1, 2
ROLE_NAMES = {1: "USB1", 2: "USB2"}

CAP_SINGLE = 1 << 0
CAP_CONTINUOUS = 1 << 1
CAP_HIGH_SPEED = 1 << 2
CAP_EXT_SYNC = 1 << 3

TEMP_STATUS = {
    0: "有效", 1: "初始化中", 2: "未接入", 3: "采样故障",
    4: "校准异常", 5: "超范围", 6: "已过期",
}
TEMP_KIND = {1: "MCU 结温", 2: "传感器本体温度", 3: "AFE/PCB 温度",
             4: "环境温度", 5: "FPGA 结温"}
TEMP_KIND_SHORT = {1: "MCU 结温", 2: "传感器温度", 3: "AFE/PCB 温度",
                   4: "环境温度", 5: "FPGA 结温"}


class ProtocolError(ValueError):
    """Structural protocol violation."""


def crc16(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


def delta32(new: int, old: int) -> int:
    return (new - old) & 0xFFFFFFFF


@dataclass(frozen=True)
class Frame:
    kind: int
    sid: int = 0
    seq: int = 0
    us: int = 0
    payload: bytes = b""
    major: int = MAJOR

    def pack(self) -> bytes:
        raw = HEADER.pack(MAGIC, self.major, self.kind, len(self.payload), self.sid,
                          self.seq & 0xFFFFFFFF, self.us & 0xFFFFFFFF) + self.payload
        return raw + CRC.pack(crc16(raw))

    def name(self) -> str:
        return TYPE_NAMES.get(self.kind, f"0x{self.kind:02X}")


def unpack_frame(blob: bytes) -> Frame:
    """Parse exactly one complete frame (used for trace files and tests)."""
    if len(blob) < HEADER.size + CRC.size:
        raise ProtocolError("frame shorter than header+CRC")
    magic, ver, kind, n, sid, seq, us = HEADER.unpack_from(blob, 0)
    if magic != MAGIC:
        raise ProtocolError("bad magic")
    if ver != MAJOR:
        raise ProtocolError("unsupported major")
    if len(blob) != HEADER.size + n + CRC.size:
        raise ProtocolError("length mismatch")
    payload = blob[HEADER.size:HEADER.size + n]
    if crc16(blob[:HEADER.size + n]) != CRC.unpack_from(blob, HEADER.size + n)[0]:
        raise ProtocolError("bad CRC")
    return Frame(kind, sid, seq, us, bytes(payload), ver)


class Stream:
    """Per-physical-port framing buffer with resynchronisation and counters."""

    def __init__(self):
        self.buf = bytearray()
        self.data_len: Optional[int] = None
        self.bad_crc = 0
        self.bad_header = 0
        self.expired = 0
        self.unknown = 0
        self._last_feed = 0.0

    def feed(self, chunk: bytes):
        self.buf.extend(chunk)
        out = []
        b = self.buf
        while True:
            p = b.find(MAGIC)
            if p < 0:
                b[:] = b[-1:] if b.endswith(MAGIC[:1]) else b""
                break
            if p:
                del b[:p]
            if len(b) < HEADER.size:
                break
            _, ver, k, n, sid, seq, us = HEADER.unpack_from(b)
            fixed = FIXED_PAYLOAD.get(k)
            bad = False
            if ver != MAJOR:
                bad = True
            elif fixed is not None and n != fixed:
                bad = True
            elif k == INFO and not 40 <= n <= 1024:
                bad = True
            elif k == DATA and (not sid or n == 0 or n % 2 or
                                (self.data_len is not None and n != self.data_len)):
                bad = True
            elif k == TEMP and not 5 <= n <= 1024:
                bad = True
            if bad:
                self.bad_header += 1
                del b[:1]
                continue
            total = n + HEADER.size + CRC.size
            if len(b) < total:
                break
            if crc16(b[:total - 2]) != CRC.unpack_from(b, total - 2)[0]:
                self.bad_crc += 1
                del b[:1]
                continue
            out.append(Frame(k, sid, seq, us, bytes(b[16:total - 2])))
            del b[:total]
        return out

    def expire(self):
        """Drop one byte of a stalled partial frame and retry (per protocol)."""
        if self.buf:
            self.expired += 1
            del self.buf[:1]
        return self.feed(b"")

    def pending_bytes(self) -> int:
        return len(self.buf)


def pack_info_payload(*, minor, role, model, uid: bytes, boot, rows, cols, fmt, map_id,
                      max_acq, max_port, caps, tlvs=()) -> bytes:
    base = INFO_STRUCT.pack(minor, role, model, uid, boot, rows, cols, fmt, map_id,
                            max_acq, max_port, caps)
    extra = bytearray()
    for tag, value in tlvs:
        if not 0 <= tag <= 255 or not 0 <= len(value) <= 255:
            raise ValueError("TLV out of range")
        extra += bytes((tag, len(value))) + value
    return base + bytes(extra)


def tlv(tag: int, value: bytes) -> bytes:
    return bytes((tag, len(value))) + value


@dataclass(frozen=True)
class TempDesc:
    source_id: int
    kind: int
    period_ms: int


@dataclass(frozen=True)
class BidirInfo:
    ext_version: int
    flags: int
    port_count: int
    profile_id: int
    profile_rev: int
    rows_pins: tuple
    cols_pins: tuple
    limits: tuple  # ((mode, direction, mhz), ...)

    def limit(self, mode: int, direction: int):
        for m, d, mhz in self.limits:
            if (m, d) == (mode, direction):
                return mhz
        return None

    def supports(self, direction: int) -> bool:
        return bool(self.flags & direction)


@dataclass(frozen=True)
class Info:
    minor: int
    role: int
    model: int
    uid: bytes
    boot: int
    rows: int
    cols: int
    fmt: int
    map_id: int
    max_acq: int
    max_port: int
    caps: int
    tlvs: tuple
    app_version: Optional[str] = None
    hw_revision: Optional[str] = None
    app_semver: Optional[SemVer] = None
    version_state: str = "missing"       # missing | valid | invalid | duplicate
    version_problem: str = ""
    temp_sources: tuple = ()             # tuple[TempDesc]
    temp_problem: str = ""
    bidir: Optional[BidirInfo] = None
    bidir_problem: str = ""
    mode_table: tuple = ()               # ((mode, mhz), ...)

    @property
    def uid_hex(self) -> str:
        return self.uid.hex().upper()

    @property
    def key(self) -> str:
        return f"{self.model}:{self.uid_hex}"

    @property
    def data_len(self) -> int:
        return 2 * self.rows * self.cols

    @property
    def cap_single(self) -> bool:
        return bool(self.caps & CAP_SINGLE)

    @property
    def cap_continuous(self) -> bool:
        return bool(self.caps & CAP_CONTINUOUS)

    @property
    def cap_high_speed(self) -> bool:
        return bool(self.caps & CAP_HIGH_SPEED)

    @property
    def has_temp(self) -> bool:
        return bool(self.temp_sources)

    def temp_desc(self, source_id: int):
        for d in self.temp_sources:
            if d.source_id == source_id:
                return d
        return None

    def tlv_values(self, tag: int):
        return [v for k, v in self.tlvs if k == tag]

    def signature(self):
        """Fields that must agree between two ports of the same physical board."""
        return (self.model, self.uid.hex(), self.boot, self.rows, self.cols, self.fmt,
                self.map_id, self.app_version, self.hw_revision,
                tuple((d.source_id, d.kind, d.period_ms) for d in self.temp_sources))


def _decode_text(raw: bytes) -> Optional[str]:
    if not 1 <= len(raw) <= 64:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text.isprintable() or text.strip() != text:
        return None
    return text


def _parse_temp_tlv(info_minor: int, tlvs):
    values = [v for t, v in tlvs if t == TEMP_TAG]
    if not values:
        return (), ""
    if info_minor < 1:
        return (), "温度声明需要 minor>=1"
    if len(values) != 1:
        return (), "温度声明重复"
    v = values[0]
    if len(v) < 5 or len(v) > 65 or v[0] != 1 or (len(v) - 1) % TEMP_DESC.size:
        return (), "温度声明长度或版本非法"
    out = []
    seen = set()
    for i in range(1, len(v), TEMP_DESC.size):
        sid, kind, period = TEMP_DESC.unpack_from(v, i)
        if sid == 0 or sid in seen or not 100 <= period <= 60000:
            return (), "温度源编号、重复或周期非法"
        seen.add(sid)
        out.append(TempDesc(sid, kind, period))
    return tuple(out), ""


def _parse_bidir(info_minor, tlvs, rows, cols, model):
    present = [t for t in (BIDIR_META_TAG, BIDIR_ROWS_TAG, BIDIR_COLS_TAG, BIDIR_LIMIT_TAG)
               if any(k == t for k, _ in tlvs)]
    if not present:
        return None, ""
    if info_minor < 1:
        return None, "双向扩展需要 minor>=1"
    if model != 0xFF01:
        # Only the documented simulation model is allowed to use the draft extension.
        return None, "非模拟型号不启用双向草案"
    groups = {t: [v for k, v in tlvs if k == t] for t in (BIDIR_META_TAG, BIDIR_ROWS_TAG,
                                                           BIDIR_COLS_TAG, BIDIR_LIMIT_TAG)}
    if any(len(g) != 1 for g in groups.values()):
        return None, "双向扩展缺失或重复"
    if len(groups[BIDIR_META_TAG][0]) != BIDIR_META.size:
        return None, "双向扩展头长度错误"
    ver, flags, count, profile, rev = BIDIR_META.unpack(groups[BIDIR_META_TAG][0])
    if ver != 1 or flags not in (1, 2, 3) or not profile or not rev or count < 1:
        return None, "双向扩展头字段错误"
    rb = groups[BIDIR_ROWS_TAG][0]
    cb = groups[BIDIR_COLS_TAG][0]
    if len(rb) != rows * 2 or len(cb) != cols * 2:
        return None, "端口表长度与行列数不一致"
    rp = struct.unpack("<%dH" % rows, rb)
    cp = struct.unpack("<%dH" % cols, cb)
    pins = list(rp) + list(cp)
    if any(p >= count for p in pins) or len(set(pins)) != len(pins):
        return None, "端口越界或重复"
    lim = groups[BIDIR_LIMIT_TAG][0]
    if not lim or len(lim) % BIDIR_LIMIT.size:
        return None, "方向速率表长度错误"
    limits = []
    seen = set()
    for i in range(0, len(lim), BIDIR_LIMIT.size):
        mode, dr, mhz = BIDIR_LIMIT.unpack_from(lim, i)
        if mode == 0 or dr not in (DIR_FWD, DIR_REV) or not (flags & dr) or (mode, dr) in seen:
            return None, "方向速率表项错误"
        seen.add((mode, dr))
        limits.append((mode, dr, mhz))
    return BidirInfo(ver, flags, count, profile, rev, tuple(rp), tuple(cp), tuple(limits)), ""


def parse_info(frame: Frame) -> Info:
    if frame.kind != INFO or frame.sid != 0:
        raise ProtocolError("not an INFO frame")
    if not 40 <= len(frame.payload) <= 1024:
        raise ProtocolError("INFO length")
    (minor, role, model, uid, boot, rows, cols, fmt, map_id, max_acq, max_port,
     caps) = INFO_STRUCT.unpack_from(frame.payload)
    if uid in (bytes(12), b"\xff" * 12):
        raise ProtocolError("invalid UID")
    if role not in (ROLE_USB, ROLE_UART):
        raise ProtocolError("invalid role")
    if boot == 0 or rows == 0 or cols == 0:
        raise ProtocolError("zero boot or geometry")
    if fmt != 1:
        raise ProtocolError("unsupported resistance format")
    if rows * cols > 32767 or 2 * rows * cols > 65535:
        raise ProtocolError("matrix too large")
    tlvs = []
    i = INFO_STRUCT.size
    while i < len(frame.payload):
        if i + 2 > len(frame.payload):
            raise ProtocolError("truncated TLV header")
        tag, n = frame.payload[i], frame.payload[i + 1]
        i += 2
        if i + n > len(frame.payload):
            raise ProtocolError("truncated TLV value")
        tlvs.append((tag, bytes(frame.payload[i:i + n])))
        i += n
    tlvs = tuple(tlvs)

    # --- Version tags (1 = application SemVer, 2 = hardware revision) ---
    def _vals(tag):
        return [v for t, v in tlvs if t == tag]

    v1, v2 = _vals(VERSION_TAG), _vals(HARDWARE_TAG)
    version_state = "missing"
    version_problem = ""
    app_version = None
    hw_revision = None
    app_semver = None
    if v1 or v2:
        if len(v1) > 1 or len(v2) > 1:
            version_state, version_problem = "duplicate", "版本字段重复"
        elif len(v1) != 1 or len(v2) != 1:
            version_state, version_problem = "invalid", "版本字段不全"
        else:
            app_text = _decode_text(v1[0])
            hw_text = _decode_text(v2[0])
            if app_text is None or hw_text is None:
                version_state, version_problem = "invalid", "版本字段非法"
            else:
                sv = parse_semver(app_text)
                if sv is None:
                    version_state, version_problem = "invalid", "应用固件版本不是合法 SemVer"
                else:
                    version_state = "valid"
                    app_version, hw_revision, app_semver = app_text, hw_text, sv

    temp_sources, temp_problem = _parse_temp_tlv(minor, tlvs)

    temp_sources, temp_problem = _parse_temp_tlv(minor, tlvs)
    bidir, bidir_problem = _parse_bidir(minor, tlvs, rows, cols, model)

    mode_table = []
    for raw in (v for t, v in tlvs if t == MODE_TABLE_TAG):
        if len(raw) % 5:
            mode_table = []
            break
        for i in range(0, len(raw), 5):
            mode, mhz = struct.unpack_from("<BI", raw, i)
            if mode:
                mode_table.append((mode, mhz))
    return Info(minor, role, model, uid, boot, rows, cols, fmt, map_id, max_acq,
                max_port, caps, tlvs, app_version, hw_revision, app_semver,
                version_state, version_problem, temp_sources, temp_problem,
                bidir, bidir_problem, tuple(mode_table))


def parse_ack(payload: bytes):
    if len(payload) != ACK_STRUCT.size:
        raise ProtocolError("ACK size")
    original, result, reserved, mhz = ACK_STRUCT.unpack(payload)
    return {"original": original, "result": result, "reserved": reserved, "mhz": mhz}


def parse_status(payload: bytes):
    if len(payload) != STATUS_STRUCT.size:
        raise ProtocolError("STATUS size")
    keys = ("boot state owner mode fault acquired sent drop_tx invalid_frame "
            "adc_overrun rx_crc_error actual_mhz").split()
    return dict(zip(keys, STATUS_STRUCT.unpack(payload)))


@dataclass(frozen=True)
class TempValue:
    source_id: int
    status: int
    value: Optional[int] = None      # signed centi-degree C (status==0 only)
    sample_us: Optional[int] = None


def parse_temp(frame: Frame, info: Info, seq: int, role: int, elapsed_us: int = 0):
    """Decode TEMP with the same rules as check_temperature.decode()."""
    if frame.kind != TEMP or frame.sid != 0 or frame.seq != seq:
        raise ProtocolError("TEMP frame/seq/sid mismatch")
    if role != info.role:
        raise ProtocolError("TEMP arrived on the other role")
    if len(frame.payload) < TEMP_HEAD.size:
        raise ProtocolError("TEMP length")
    if not info.temp_sources:
        raise ProtocolError("TEMP without a temperature declaration")
    boot, count = TEMP_HEAD.unpack_from(frame.payload)
    if boot != info.boot:
        raise ProtocolError("TEMP boot mismatch")
    if count != len(info.temp_sources):
        raise ProtocolError("TEMP source count mismatch")
    if len(frame.payload) != TEMP_HEAD.size + TEMP_ENTRY.size * count:
        raise ProtocolError("TEMP payload length")
    out = {}
    for i in range(TEMP_HEAD.size, len(frame.payload), TEMP_ENTRY.size):
        key, status, value, sample = TEMP_ENTRY.unpack_from(frame.payload, i)
        desc = info.temp_desc(key)
        if desc is None or key in out:
            raise ProtocolError("unknown or duplicate temperature source")
        if status != 0:
            out[key] = TempValue(key, status if 1 <= status <= 6 else 3, None, None)
            continue
        age = delta32(frame.us, sample)
        limit = max(3_000_000, desc.period_ms * 3000)
        if age >= 2 ** 31 or age + elapsed_us > limit:
            out[key] = TempValue(key, 6, None, None)
        else:
            out[key] = TempValue(key, 0, value, sample)
    return out


# ---------------------------------------------------------------------------
# Formal host encoders.  These functions are the only place the host builds
# frames for the wire; trace generation and the engine both call them.
# ---------------------------------------------------------------------------
def encode_get_info(seq: int, us: int = 0) -> Frame:
    return Frame(GET_INFO, 0, seq, us)


def encode_start(seq: int, boot: int, mode: int, single: bool, fmt: int, mhz: int) -> Frame:
    payload = START_STRUCT.pack(boot, mode, 1 if single else 0, fmt, mhz)
    return Frame(START, 0, seq, 0, payload)


def encode_start_dir(seq: int, boot: int, mode: int, single: bool, fmt: int, mhz: int,
                     map_id: int, profile_id: int, profile_rev: int, direction: int) -> Frame:
    payload = START_DIR_STRUCT.pack(boot, mode, 1 if single else 0, fmt, mhz,
                                    map_id, profile_id, profile_rev, direction)
    return Frame(START_DIR, 0, seq, 0, payload)


def encode_stop(seq: int, sid: int) -> Frame:
    return Frame(STOP, sid, seq, 0)


def encode_ping(seq: int, sid: int) -> Frame:
    return Frame(PING, sid, seq, 0)


def encode_get_status(seq: int) -> Frame:
    return Frame(GET_STATUS, 0, seq, 0)


def encode_get_temp(seq: int) -> Frame:
    return Frame(GET_TEMP, 0, seq, 0)


def frame_hex(frame: Frame) -> str:
    return frame.pack().hex().upper()
