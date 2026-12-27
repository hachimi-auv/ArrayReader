"""python -B check_v1.py 执行离线协议检查。加 --write 可重新生成示例。"""
from pathlib import Path
import sys
import struct
import resistance16 as r
from protocol_v1 import (Frame, HEADER, INFO, START, ACK, STATUS, GET_INFO, START_REQ,
                         STOP, GET_STATUS, PING, ACK_R, STATUS_R, INFO_R, DATA,
                         read_info, group_ports, delta32, Stream, matrix_codes, crc)

def probe(role=1, number=1, n=12, boot=123):
    return Frame(INFO_R, 0, 1, 25000, INFO.pack(
        0, role, 1 if n==12 else 2, bytes([number])*12, boot, n, n, 1, 1,
        520833, 520833 if role == 1 else 10000, 7 if role==1 else 3)
        + bytes([0x90, 2, 0xaa, 0xbb]))

def check():
    r.self_check()
    assert crc(b'123456789') == 0x29b1
    assert [x.size for x in (HEADER, INFO, START, ACK, STATUS)] == [16,40,12,8,36]
    get = Frame(GET_INFO, seq=1)
    inf = probe()
    info = read_info(inf)
    cmd = Frame(START_REQ,seq=2,payload=START.pack(123,2,0,1,500000))
    ack = Frame(ACK_R,9,2,30000,ACK.pack(START_REQ,0,0,500000))
    values = [r.encode_ohms(v) for v in (2000,4000,25000,5e6,1e7,1e8)]
    raw = values + [r.SATURATED, r.OVER_RANGE, r.INVALID] + list(range(135))
    sample = Frame(DATA,9,0,31000,r.PAYLOAD.pack(*raw))
    ping = Frame(PING,9,3)
    pong = Frame(ACK_R,9,3,32900,ACK.pack(PING,0,0,0))
    stat = Frame(GET_STATUS,seq=4)
    report = Frame(STATUS_R,9,4,32950,STATUS.pack(123,1,1,2,0,1,1,0,0,0,0,500000))
    stop = Frame(STOP,9,5)
    end = Frame(ACK_R,9,5,32980,ACK.pack(STOP,0,0,0))
    frames = [get,inf,cmd,ack,sample,ping,pong,stat,report,stop,end]
    batch = b''.join(f.pack() for f in frames)
    assert len(sample.pack()) == 306
    assert Stream().feed(batch) == frames
    for split in range(len(batch)+1):
        s = Stream()
        s.data_len = 288
        assert s.feed(batch[:split]) + s.feed(batch[split:]) == frames
    s = Stream()
    corrupt = bytearray(sample.pack())
    corrupt[48] ^= 1
    data = b'\x00\x11\xa5' + corrupt + batch
    assert [f for x in data for f in s.feed(bytes([x]))] == frames
    assert s.bad_crc == 1
    s = Stream()
    s.data_len = 288
    bad = bytearray(sample.pack())
    bad[4:6] = b'\xff\xff'
    assert s.feed(bad + get.pack()) == [get] and s.bad_header > 0
    assert not s.feed(sample.pack()[:30]+get.pack()) and s.expire()==[get]
    assert delta32(5, 0xfffffffe)==7
    assert matrix_codes(sample,info,9) == tuple(raw)
    try:
        matrix_codes(sample,info,8)
    except ValueError:
        pass
    else:
        raise AssertionError("old session accepted")
    ports = {'COM7':info, 'COM18':read_info(probe(2)),
             'COM4':read_info(probe(1,2)), 'COM19':read_info(probe(1,3,32))}
    groups = group_ports(ports)
    assert len(groups)==3 and not any(g['conflict'] for g in groups.values())
    assert groups[info['key']]['roles'] == {1:['COM7'], 2:['COM18']}
    assert group_ports({**ports,'COM9':info})[info['key']]['conflict']
    assert group_ports({'A':info,'B':read_info(probe(2,boot=124))})[info['key']]['conflict']
    for n in (12,32,100):
        d=read_info(probe(1,4,n))
        f=Frame(DATA,1,0,1,bytes(2*n*n))
        assert len(f.pack())==18+2*n*n and len(matrix_codes(f,d,1))==n*n
    print('OK: CRC, fields, framing, all',len(batch)+1,'split points, byte stream, corruption, timeout, wrap, session, pairing, conflicts, sizes')
    print("GET_INFO", get.pack().hex(' '))
    print("START",cmd.pack().hex(' '))
    print("DATA first 28 bytes",sample.pack()[:28].hex(' '),'CRC',sample.pack()[-2:].hex(' '))
    directory = Path(__file__).resolve().parent
    for name, blob in [('matrix_306.bin',sample.pack()),('dialogue.bin',batch)]:
        path=directory/name
        if '--write' in sys.argv:
            path.write_bytes(blob)
        assert path.read_bytes()==blob
    print('OK: both fixture files')

if __name__ == '__main__':
    check()
