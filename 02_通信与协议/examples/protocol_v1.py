"""协议 V1.0 参考封包、串流重组与多接口归并。无端口操作。Python 3.9+。"""
from dataclasses import dataclass
import binascii
import struct

MAGIC = b'\xa5\x5a'
HEADER = struct.Struct('<2sBBHHII')
INFO = struct.Struct('<BBH12sIHHHHIII')
START = struct.Struct('<IBBHI')
ACK = struct.Struct('<BBHI')
STATUS = struct.Struct('<IBBBBIIIIIII')
CRC = struct.Struct('<H')
GET_INFO, START_REQ, STOP, PING, GET_STATUS = 1, 2, 3, 4, 5
INFO_R, DATA, ACK_R, STATUS_R = 0x81, 0x40, 0x80, 0x85
MAX_LEN = 65535
FIXED = {GET_INFO:0, START_REQ:START.size, STOP:0, PING:0, GET_STATUS:0,
         ACK_R:ACK.size, STATUS_R:STATUS.size}

def crc(data):
    return binascii.crc_hqx(data, 0xffff)

@dataclass(frozen=True)
class Frame:
    kind: int
    sid: int = 0
    seq: int = 0
    us: int = 0
    payload: bytes = b''

    def pack(self):
        raw = HEADER.pack(MAGIC, 1, self.kind, len(self.payload), self.sid,
                          self.seq, self.us) + self.payload
        return raw + CRC.pack(crc(raw))

class Stream:
    """每个物理连接创建一个实例。超时由外层单调时钟触发 expire。"""
    def __init__(self):
        self.buf = bytearray()
        self.data_len = None
        self.bad_crc = self.bad_header = self.expired = 0

    def expire(self):
        if self.buf:
            self.expired += 1
            del self.buf[:1]
        return self.feed(b'')

    def feed(self, chunk):
        self.buf.extend(chunk)
        out = []
        b = self.buf
        while True:
            p = b.find(MAGIC)
            if p < 0:
                b[:] = b[-1:] if b.endswith(MAGIC[:1]) else b''
                break
            if p:
                del b[:p]
            if len(b) < HEADER.size:
                break
            _, ver, k, n, sid, seq, us = HEADER.unpack_from(b)
            if (ver != 1 or (k in FIXED and n != FIXED[k])
                    or (k == INFO_R and not INFO.size <= n <= 1024)
                    or (k == DATA and (not sid or not n or n % 2 or
                        (self.data_len is not None and n != self.data_len)))):
                self.bad_header += 1
                del b[:1]
                continue
            total = n + HEADER.size + CRC.size
            if len(b) < total:
                break
            if crc(b[:total-2]) != CRC.unpack_from(b, total-2)[0]:
                self.bad_crc += 1
                del b[:1]
                continue
            out.append(Frame(k, sid, seq, us, bytes(b[16:total-2])))
            del b[:total]
        return out

def read_info(frame):
    if frame.kind != INFO_R or frame.sid != 0 or not INFO.size <= len(frame.payload) <= 1024:
        raise ValueError('not INFO')
    fields = ('minor role model uid boot rows cols fmt map_id max_acq max_port caps').split()
    d = dict(zip(fields, INFO.unpack_from(frame.payload)))
    if (d['uid'] in (bytes(12), b'\xff'*12) or d['role'] not in (1, 2)
            or not d['boot'] or not d['rows'] or not d['cols']):
        raise ValueError('invalid identity or geometry')
    d['key'] = (d['model'], d['uid'].hex())
    d['data_len'] = 2 * d['rows'] * d['cols']
    if d['fmt'] != 1 or d['data_len'] > MAX_LEN:
        raise ValueError('unsupported matrix')
    d['tlv'] = []
    i = INFO.size
    while i < len(frame.payload):
        if i+2 > len(frame.payload):
            raise ValueError('truncated TLV')
        tag, n = frame.payload[i:i+2]
        i += 2
        if i+n > len(frame.payload):
            raise ValueError('truncated TLV value')
        d['tlv'].append((tag, frame.payload[i:i+n]))
        i += n
    return d

def group_ports(port_to_info):
    """只传入握手成功、未过期的快照。冲突时禁止自动配对。"""
    groups = {}
    for port, d in port_to_info.items():
        identity = (d['boot'], d['rows'], d['cols'], d['fmt'], d['map_id'])
        g = groups.setdefault(d['key'], {'identity':identity, 'roles':{}, 'conflict':False})
        ports = g['roles'].setdefault(d['role'], [])
        if g['identity'] != identity or ports:
            g['conflict'] = True
        ports.append(port)
    return groups

def delta32(new, old):
    return (new - old) & 0xffffffff

def matrix_codes(frame, info, sid):
    if (frame.kind != DATA or not sid or frame.sid != sid
            or len(frame.payload) != info['data_len']):
        raise ValueError('wrong session or length')
    return struct.unpack('<%dH' % (info['rows'] * info['cols']), frame.payload)
