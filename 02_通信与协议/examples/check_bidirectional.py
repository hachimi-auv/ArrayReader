"""双向前端协议草案的离线测试向量。无真实 I/O。python -B check_bidirectional.py"""
import json
import struct
import sys
from pathlib import Path

from protocol_v1 import (ACK, ACK_R, DATA, GET_INFO, INFO, INFO_R, START, Frame, Stream,
                         matrix_codes, read_info, group_ports)

HERE = Path(__file__).resolve().parent
META = struct.Struct('<BBHHI')
LIMIT = struct.Struct('<BBI')
REQUEST = struct.Struct('<IBBHIHHIB3x')
START_DIR = 0x06
FWD, REV = 1, 2
SIM = 0xff01
# 此处 model、boot、UID 只是测试值，不可拿来控制实板。
EXAMPLE = dict(rows=[4, 1], cols=[3, 0, 2])
EXAMPLE_LIMIT = 10000


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def validate(wiring, count):
    rows, cols = wiring['rows'], wiring['cols']
    require(type(count) is int and 1 <= count <= 65535, '端口数错误')
    require(all(isinstance(x, list) and 1 <= len(x) <= 127
                for x in (rows, cols)), '行列为空或 TLV 超长')
    pins = rows + cols
    require(all(type(p) is int and 0 <= p < count for p in pins), '端口越界')
    require(len(set(pins)) == len(pins), '重复或行列交叉')
    require(len(pins) == count or wiring.get('unused_physically_open') is True,
            '板端接线档案尚未确认未用端口开路')
    return rows, cols


def capture(wiring, count, direction, logical):
    """模拟硬件按物理编号升序采样，再按实际物理编号还原。"""
    rows, cols = validate(wiring, count)
    require(direction in (FWD, REV), '只允许一个方向')
    require(len(logical) == len(rows)*len(cols), '缺测')
    drive, receive = (rows, cols) if direction == FWD else (cols, rows)
    physical = {frozenset((a,b)): logical[i*len(cols)+j]
                for i,a in enumerate(rows) for j,b in enumerate(cols)}
    ri = {p:i for i,p in enumerate(rows)}
    ci = {p:j for j,p in enumerate(cols)}
    out = [None]*len(logical)
    for tx in drive:
        require(tx not in receive, 'TX 与 RX 冲突')
        for rx in sorted(receive):
            row, col = (tx, rx) if direction == FWD else (rx, tx)
            k = ri[row]*len(cols)+ci[col]
            require(out[k] is None, '重复采样')
            out[k] = physical[frozenset((tx, rx))]
    require(None not in out, '缺失坐标')
    return tuple(out)


def tlv(tag, data):
    return bytes([tag, len(data)])+data


def words(a):
    return struct.pack('<%dH' % len(a), *a)


def info_example(wiring, count, role=1, rev=7, uid=None):
    rows, cols = validate(wiring, count)
    base = INFO.pack(1, role, SIM, uid or bytes.fromhex('0123456789ABCDEF12345678'),
                     123, len(rows), len(cols), 1, 9, EXAMPLE_LIMIT,
                     EXAMPLE_LIMIT, 3)
    ext = (tlv(0x10, META.pack(1, 3, count, 11, rev))
           + tlv(0x11, words(rows)) + tlv(0x12, words(cols))
           + tlv(0x13, LIMIT.pack(2, FWD, EXAMPLE_LIMIT)
                 + LIMIT.pack(2, REV, EXAMPLE_LIMIT)))
    return Frame(INFO_R, 0, 1, 100, base+ext)


def describe(d, open_pins_confirmed=False):
    """仅模拟设备。开路确认来自板端档案，不由未知串口或 UI 默认授权。"""
    require(d['model'] == SIM and d['minor'] >= 1, '不支持双向模拟')
    tags = {}
    for tag, data in d['tlv']:
        if tag in (0x10, 0x11, 0x12, 0x13):
            require(tag not in tags, '重复定义')
            tags[tag] = data
    require(len(tags) == 4 and len(tags[0x10]) == META.size, '扩展不全')
    ver, flags, count, profile, rev = META.unpack(tags[0x10])
    require(ver == 1 and flags in (1,2,3) and profile and rev, '扩展头错误')
    pins = {'unused_physically_open':open_pins_confirmed}
    for k,t in [('rows',0x11), ('cols',0x12)]:
        require(len(tags[t]) == d[k]*2, '接线尺寸不匹配')
        pins[k] = list(struct.unpack('<%dH' % d[k], tags[t]))
    rows, cols = validate(pins, count)
    require(tags[0x13] and len(tags[0x13]) % LIMIT.size == 0, '速率表长度错误')
    limits = {}
    for mode,dir_id,mhz in LIMIT.iter_unpack(tags[0x13]):
        key = mode,dir_id
        require(mode > 0 and dir_id in (FWD, REV) and flags & dir_id
                and key not in limits, '速率表项错误')
        limits[key] = mhz
    return (count, profile, rev, flags, tuple(rows), tuple(cols)), limits


def parse_command(d, cmd):
    """只示范已注册模拟板的无状态校验。会话占用、去重、看门狗另测。"""
    descriptor, limits = describe(d)
    _, profile, rev, _, _, _ = descriptor
    require(cmd.kind == START_DIR and cmd.sid == 0 and
            len(cmd.payload) == REQUEST.size and not any(cmd.payload[-3:]),
            '启动命令非法')
    boot, mode, single, fmt, mhz, map_id, pid, version, dr = REQUEST.unpack(cmd.payload)
    require((boot, fmt, map_id, pid, version) ==
            (d['boot'], d['fmt'], d['map_id'], profile, rev), '板或映射已改变')
    require((mode, dr) in limits, '方向或模式未开放')
    cap = min(limits[mode,dr], d['max_port'], d['max_acq'])
    require((single == 1 and d['caps'] & 1 and mhz == 0) or
            (single == 0 and d['caps'] & 2 and 0 < mhz <= cap), '权限或速率错误')
    return dr


def request(direction=REV, rev=7, mhz=EXAMPLE_LIMIT):
    return Frame(START_DIR, 0, 2, 0,
                 REQUEST.pack(123, 2, 0, 1, mhz, 9, 11, rev, direction))


def must_reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError('应拒绝的输入被接受')


def fixture(label, wiring, count, codes):
    """合成两次单次扫描的双向对话，按正常先后排列，两次均自动停止。"""
    uid = b'BIDIR-TEST' + struct.pack('<H', count)
    info = info_example(wiring, count, uid=uid)
    d = read_info(info)
    frames = []
    for dr in (FWD, REV):
        seq = 2*dr - 1
        t = (dr-1)*100000
        sid = 30+dr
        start = Frame(START_DIR, 0, seq+1, 0,
                      REQUEST.pack(d['boot'], 2, 1, 1, 0, d['map_id'], 11, 7, dr))
        require(parse_command(d, start) == dr, '单次方向错误')
        scan = capture(wiring, count, dr, codes)
        frames.extend([Frame(GET_INFO, seq=seq),
                       Frame(INFO_R, 0, seq, t+100, info.payload), start,
                       Frame(ACK_R, sid, seq+1, t+150, ACK.pack(START_DIR,0,0,0)),
                       Frame(DATA, sid, 0, t+200, words(scan))])
    path = HERE / ('sim_' + label + '_both.bin')
    if '--write' in sys.argv:
        path.write_bytes(b''.join(f.pack() for f in frames))
    parsed = Stream().feed(path.read_bytes())
    require(parsed == frames and len(parsed) == 10, '回放样例与协议不一致')
    for i in (0,5):
        dev = read_info(parsed[i+1])
        require(parse_command(dev,parsed[i+2]) == (1 if i == 0 else 2), '方向错误')
        require(matrix_codes(parsed[i+4],dev,parsed[i+3].sid) == codes, '取码错位')
    print('OK', path.name, path.stat().st_size, 'bytes')


def check():
    require(REQUEST.size == 24 and START.size == 12, '结构长度错误')
    logical = (101, 102, 103, 201, 202, 203)
    tests = [('2x3', EXAMPLE, 5)]
    for file in sorted((HERE/'profiles').glob('*.json')):
        tests.append((file.stem, json.loads(file.read_text('utf-8-sig')), 64))
    require(len(tests) >= 5, '缺少接线样例')
    tests.append(('100x100', dict(rows=list(range(0,200,2)),
                                   cols=list(range(1,200,2))), 200))
    for label, plan, n in tests:
        rows, cols = validate(plan,n)
        size = len(rows)*len(cols)
        codes = logical if n == 5 else tuple(range(size-3))+(65533,65534,65535)
        if label == '24x40':
            codes = tuple(32000+6*i for i in range(size-3))+(65533,65534,65535)
        inf = info_example(plan,n)
        d = read_info(inf)
        desc,_ = describe(d, plan.get('unused_physically_open') is True)
        require(desc[4:] == (tuple(rows),tuple(cols)), '端口表错误')
        if label in ('2x3', '24x40'):
            fixture(label,plan,n,codes)
        for direction in (FWD, REV):
            ordered = capture(plan,n,direction,codes)
            sample = Frame(DATA, direction, 0, 120, words(ordered))
            require(len(sample.pack()) == 18+size*2, '帧长错误')
            require(matrix_codes(sample,d,direction) == codes, '坐标或标志错误')
            must_reject(matrix_codes,sample,d,3-direction)
        print('OK',label,'FWD+REV',size,'points',len(sample.pack()),'bytes')
    for bad in [dict(rows=[],cols=[0]),dict(rows=[0,0],cols=[1,2,3]),
                dict(rows=[0,1],cols=[1,2,3]),dict(rows=[4],cols=[1,2,3,5]),
                dict(rows=[0,1],cols=[2]),dict(rows=[False,1],cols=[2,3,4])]:
        must_reject(validate,bad,5)
    d = read_info(info_example(EXAMPLE,5))
    u = read_info(info_example(EXAMPLE,5,2))
    require(not group_ports({'A':d,'B':u})[d['key']]['conflict'] and
            describe(d)[0] == describe(u)[0], '同板双口配对异常')
    changed = read_info(info_example(EXAMPLE,5,2,8))
    require(describe(d)[0] != describe(changed)[0], '未发现双口版本冲突')
    must_reject(describe, dict(d,tlv=d['tlv'][:-1]))
    must_reject(describe, dict(d,tlv=d['tlv']+[d['tlv'][0]]))
    must_reject(describe, dict(d,rows=3))
    legacy = next(read_info(x) for x in Stream().feed((HERE/'dialogue.bin').read_bytes())
                  if x.kind == INFO_R)
    must_reject(parse_command,legacy,request())
    must_reject(parse_command,changed,request())
    for cmd in [request(3),request(rev=6),request(mhz=10001),
                Frame(START_DIR,0,2,0,request().payload[:-1]+bytes([1]))]:
        must_reject(parse_command,d,cmd)
    for dr in (FWD,REV):
        require(parse_command(d,request(dr)) == dr, '方向解析错误')
    info = info_example(EXAMPLE,5)
    frames = [info,request(), Frame(ACK_R,17,2,140,ACK.pack(START_DIR,0,0,EXAMPLE_LIMIT)),
              Frame(DATA,17,0,150,words(logical))]
    blob = b''.join(f.pack() for f in frames)
    for cut in range(len(blob)+1):
        parser = Stream()
        require(parser.feed(blob[:cut])+parser.feed(blob[cut:]) == frames,'跨包错误')
    print('OK invalid wiring, old board, pairing, stale profile, permissions,',
          len(blob)+1,'split points')
    print('SIM only. START_DIR REV sample', request().pack().hex(' '))


if __name__ == '__main__':
    check()
