"""ZH: V1.0 字节协议的主机端实现，以及有文档的 V1.1 草稿扩展（温度 TLV 0x20、START_DIR 与方向 TLV）。
02_通信与协议 的共享基线只读。本模块生成的所有帧使用与 check_v1.py / check_temperature.py /
check_bidirectional.py 相同的帧结构、小端字段和 CRC-16/CCITT-FALSE。

EN: Host-side implementation of the V1.0 byte protocol plus the documented
V1.1 draft extensions (temperature TLV 0x20, START_DIR and direction TLVs).
The shared baseline in 02_通信与协议 is read-only.  All wire frames generated
by this module use the same framing, little-endian fields and CRC-16/CCITT-FALSE
as check_v1.py / check_temperature.py / check_bidirectional.py.
"""
from __future__ import annotations
from .i18n import tr as _tr

import binascii
import struct
from dataclasses import dataclass, field
from typing import Optional

from .semver import SemVer, parse_semver

MAGIC = b"\xa5\x5a"
MAJOR = 1
HEADER = struct.Struct("<2sBBHHII")         # 16 bytes | ZH: 16字节
CRC = struct.Struct("<H")
INFO_STRUCT = struct.Struct("<BBH12sIHHHHIII")  # 40 bytes | ZH: 40字节
START_STRUCT = struct.Struct("<IBBHI")       # 12 bytes | ZH: 12字节
ACK_STRUCT = struct.Struct("<BBHI")          # 8 bytes | ZH: 8字节
STATUS_STRUCT = struct.Struct("<IBBBBIIIIIII")  # 36 bytes | ZH: 36字节
START_DIR_STRUCT = struct.Struct("<IBBHIHHIB3x")  # 24 bytes | ZH: 24字节
TEMP_HEAD = struct.Struct("<IB")             # 5 bytes | ZH: 5字节
TEMP_ENTRY = struct.Struct("<BBhI")          # 8 bytes | ZH: 8字节
BIDIR_META = struct.Struct("<BBHHI")         # 10 bytes | ZH: 10字节
BIDIR_LIMIT = struct.Struct("<BBI")          # 6 bytes | ZH: 6字节
TEMP_DESC = struct.Struct("<BBH")            # 4 bytes | ZH: 4字节
VERSION_TAG = 1
HARDWARE_TAG = 2
MODE_TABLE_TAG = 3
TEMP_TAG = 0x20
BIDIR_META_TAG = 0x10
BIDIR_ROWS_TAG = 0x11
BIDIR_COLS_TAG = 0x12
BIDIR_LIMIT_TAG = 0x13

# Host -> board | ZH: 主机->主板
GET_INFO = 0x01
START = 0x02
STOP = 0x03
PING = 0x04
GET_STATUS = 0x05
START_DIR = 0x06
GET_TEMP = 0x07
# Board -> host | ZH: 主板->主机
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

# ACK result codes | ZH: ACK结果码
ACK_OK, ACK_BUSY, ACK_BAD_SESSION, ACK_RATE_LIMIT, ACK_UNSUPPORTED = 0, 1, 2, 3, 4
ACK_NOT_READY, ACK_BAD_ARGUMENT, ACK_FAULT = 5, 6, 7
ACK_TEXT = {
    0: _tr("msg.51991a5d111a"), 1: _tr("msg.051206bd648f"), 2: _tr("msg.da59d674a433"),
    3: _tr("msg.4bd024fb1a3b"), 4: _tr("msg.a348db83d565"), 5: _tr("msg.fcb2f5cf8567"),
    6: _tr("msg.22f9e751ddb0"), 7: _tr("msg.1859554518ce"),
}

MODE_B, MODE_P2, MODE_F = 1, 2, 3
MODE_NAMES = {1: "B", 2: "P2", 3: "F", 0: "—"}
DIR_FWD, DIR_REV = 1, 2
DIR_NAMES = {1: "FWD", 2: "REV"}
DIR_CN = {"FWD": _tr("msg.f9a0b502ef3d"), "REV": _tr("msg.78e58f342970")}
ROLE_USB, ROLE_UART = 1, 2
ROLE_NAMES = {1: "USB1", 2: "USB2"}

CAP_SINGLE = 1 << 0
CAP_CONTINUOUS = 1 << 1
CAP_HIGH_SPEED = 1 << 2
CAP_EXT_SYNC = 1 << 3

TEMP_STATUS = {
    0: _tr("msg.ad385d382a9a"), 1: _tr("msg.fb0309dda465"), 2: _tr("msg.38093d864b7e"), 3: _tr("msg.92ef5e7e19e1"),
    4: _tr("msg.3f576cf3135a"), 5: _tr("msg.f62884129e00"), 6: _tr("msg.1354374f768e"),
}
TEMP_KIND = {1: _tr("msg.c8b5d759d78d"), 2: _tr("msg.80fc86124da1"), 3: _tr("msg.e9863004f345"),
             4: _tr("msg.31bfce0c0b64"), 5: _tr("msg.a2f2c9ecfff2")}
TEMP_KIND_SHORT = {1: _tr("msg.c8b5d759d78d"), 2: _tr("msg.8f4d904f89f6"), 3: _tr("msg.e9863004f345"),
                   4: _tr("msg.31bfce0c0b64"), 5: _tr("msg.a2f2c9ecfff2")}


class ProtocolError(ValueError):
    "ZH: 违反结构协议。\n\nEN: Structural protocol violation."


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
    "ZH: 准确解析一个完整的帧（用于跟踪文件和测试）。\n\nEN: Parse exactly one complete frame (used for trace files and tests)."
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
    "ZH: 具有重新同步和计数器功能的每物理端口帧缓冲区。\n\nEN: Per-physical-port framing buffer with resynchronisation and counters."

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
        "ZH: 丢弃停止的部分帧的一个字节并重试（根据协议）。\n\nEN: Drop one byte of a stalled partial frame and retry (per protocol)."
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
    limits: tuple  # ((mode, direction, mhz), ...) | ZH: （（模式，方向，mhz），...）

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
    version_state: str = "missing"       # missing | valid | invalid | duplicate | ZH: 失踪|有效 |无效|复制
    version_problem: str = ""
    temp_sources: tuple = ()             # tuple[TempDesc] | ZH: 元组[临时描述]
    temp_problem: str = ""
    bidir: Optional[BidirInfo] = None
    bidir_problem: str = ""
    mode_table: tuple = ()               # ((mode, mhz), ...) | ZH: （（模式，兆赫），...）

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
        "ZH: 同一物理板的两个端口之间必须一致的字段。\n\nEN: Fields that must agree between two ports of the same physical board."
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
        return (), _tr("msg.e26a8287029d")
    if len(values) != 1:
        return (), _tr("msg.2c6c13bb786c")
    v = values[0]
    if len(v) < 5 or len(v) > 65 or v[0] != 1 or (len(v) - 1) % TEMP_DESC.size:
        return (), _tr("msg.c957572ab590")
    out = []
    seen = set()
    for i in range(1, len(v), TEMP_DESC.size):
        sid, kind, period = TEMP_DESC.unpack_from(v, i)
        if sid == 0 or sid in seen or not 100 <= period <= 60000:
            return (), _tr("msg.e03c281a6e48")
        seen.add(sid)
        out.append(TempDesc(sid, kind, period))
    return tuple(out), ""


def _parse_bidir(info_minor, tlvs, rows, cols, model):
    present = [t for t in (BIDIR_META_TAG, BIDIR_ROWS_TAG, BIDIR_COLS_TAG, BIDIR_LIMIT_TAG)
               if any(k == t for k, _ in tlvs)]
    if not present:
        return None, ""
    if info_minor < 1:
        return None, _tr("msg.dfeb1c4aaecc")
    if model != 0xFF01:
        # Only the documented simulation model is allowed to use the draft extension. | ZH: 仅允许记录的仿真模型使用草图扩展。
        return None, _tr("msg.88f2176763c4")
    groups = {t: [v for k, v in tlvs if k == t] for t in (BIDIR_META_TAG, BIDIR_ROWS_TAG,
                                                           BIDIR_COLS_TAG, BIDIR_LIMIT_TAG)}
    if any(len(g) != 1 for g in groups.values()):
        return None, _tr("msg.8cbfe1a43476")
    if len(groups[BIDIR_META_TAG][0]) != BIDIR_META.size:
        return None, _tr("msg.9f5e3d1fc010")
    ver, flags, count, profile, rev = BIDIR_META.unpack(groups[BIDIR_META_TAG][0])
    if ver != 1 or flags not in (1, 2, 3) or not profile or not rev or count < 1:
        return None, _tr("msg.1124cb1a486c")
    rb = groups[BIDIR_ROWS_TAG][0]
    cb = groups[BIDIR_COLS_TAG][0]
    if len(rb) != rows * 2 or len(cb) != cols * 2:
        return None, _tr("msg.c348c8083d6e")
    rp = struct.unpack("<%dH" % rows, rb)
    cp = struct.unpack("<%dH" % cols, cb)
    pins = list(rp) + list(cp)
    if any(p >= count for p in pins) or len(set(pins)) != len(pins):
        return None, _tr("msg.d09a0f7666e8")
    lim = groups[BIDIR_LIMIT_TAG][0]
    if not lim or len(lim) % BIDIR_LIMIT.size:
        return None, _tr("msg.67b7c0426640")
    limits = []
    seen = set()
    for i in range(0, len(lim), BIDIR_LIMIT.size):
        mode, dr, mhz = BIDIR_LIMIT.unpack_from(lim, i)
        if mode == 0 or dr not in (DIR_FWD, DIR_REV) or not (flags & dr) or (mode, dr) in seen:
            return None, _tr("msg.a3eb25b1f930")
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

    # --- Version tags (1 = application SemVer, 2 = hardware revision) --- | ZH: --- 版本标签（1 = 应用程序 SemVer，2 = 硬件版本） ---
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
            version_state, version_problem = "duplicate", _tr("msg.fff1fd6eae25")
        elif len(v1) != 1 or len(v2) != 1:
            version_state, version_problem = "invalid", _tr("msg.f1184fec789b")
        else:
            app_text = _decode_text(v1[0])
            hw_text = _decode_text(v2[0])
            if app_text is None or hw_text is None:
                version_state, version_problem = "invalid", _tr("msg.259b6e1c133f")
            else:
                sv = parse_semver(app_text)
                if sv is None:
                    version_state, version_problem = "invalid", _tr("msg.e40d74a16d2f")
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
    value: Optional[int] = None      # signed centi-degree C (status==0 only) | ZH: 有符号的摄氏度（仅状态==0）
    sample_us: Optional[int] = None


def parse_temp(frame: Frame, info: Info, seq: int, role: int, elapsed_us: int = 0):
    "ZH: 使用与 check_temper.decode() 相同的规则解码 TEMP。\n\nEN: Decode TEMP with the same rules as check_temperature.decode()."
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
# Formal host encoders.  These functions are the only place the host builds | ZH: 正式的主机编码器。  这些函数是主机构建的唯一地方
# frames for the wire; trace generation and the engine both call them. | ZH: 电线框架；跟踪生成和引擎都调用它们。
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
