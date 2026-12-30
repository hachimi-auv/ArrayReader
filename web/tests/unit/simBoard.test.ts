import { describe, it, expect } from 'vitest';
import {
  StreamParser, decodeOhms, encodeResistance, parseAck, parseData, parseInfo, parseStatus, parseTemp,
  buildGetInfo, buildStart, buildStartDir, buildStop, buildPing, buildGetStatus, buildGetTemp, encodeFrame,
  T_DATA, T_ACK, T_INFO, T_TEMP, T_STATUS, MODEL_L1, DIR_FWD, DIR_REV
} from '../../src/core/protocol';
import { SimBoard, makeBidirFixture, makeL1Sim, makeSim32, synthOhms, uidFromText, WAVE_REFERENCE_INTERVAL_US } from '../../src/core/sim/simBoard';

function exchange(board: SimBoard, port: number, frame: ReturnType<typeof buildGetInfo>, nowUs: number): ReturnType<StreamParser['feed']> {
  const out = board.process(port, encodeFrame(frame), nowUs);
  return new StreamParser().feed(out);
}

describe('SimBoard protocol endpoint', () => {
  it('announces L1 USB1/USB2 capabilities from real INFO TLVs', () => {
    const board = makeL1Sim();
    const usb1 = exchange(board, 0, buildGetInfo(1), 1_000_000);
    expect(usb1).toHaveLength(1);
    expect(usb1[0]!.kind).toBe(T_INFO);
    const info1 = parseInfo(usb1[0]!);
    expect(info1).toMatchObject({ model: MODEL_L1, role: 1, rows: 12, cols: 12, mapId: 1, maxAcqMhz: 520833, maxPortMhz: 520833, caps: 7, firmwareVersion: '1.2.0', hardwareVersion: 'V1-mini' });
    expect(info1.tempSources).toEqual([{ sourceId: 1, kind: 1, periodMs: 1000 }]);
    expect(info1.modeTablePresent).toBe(false);
    expect(info1.uid).toEqual(uidFromText('L1-A'));
    const usb2 = exchange(board, 1, buildGetInfo(2), 1_100_000);
    const info2 = parseInfo(usb2[0]!);
    expect(info2).toMatchObject({ role: 2, maxPortMhz: 10000, caps: 3 });
    expect(usb2[0]!.seq).toBe(2);
  });

  it('accepts continuous START, allocates sid 9, emits DATA at requested rate', () => {
    const board = makeL1Sim();
    exchange(board, 0, buildGetInfo(1), 1_000_000);
    const ackFrames = exchange(board, 0, buildStart(2, 123, 2, false, 1, 123456), 2_000_000);
    expect(ackFrames).toHaveLength(1);
    const ack = parseAck(ackFrames[0]!);
    expect(ack).toMatchObject({ original: 2, result: 0, mhz: 123456 });
    expect(ackFrames[0]!.kind).toBe(T_ACK);
    expect(ackFrames[0]!.sid).toBe(9);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', sid: 9, ownerRole: 1, mhz: 123456 });
    board.poll(2_008_100);
    const dataFrames = new StreamParser().feed(board.takeOutput(0));
    expect(dataFrames).toHaveLength(1);
    const df = dataFrames[0]!;
    expect(df).toMatchObject({ kind: T_DATA, sid: 9, seq: 0, us: 2_008_100 });
    const info = parseInfo(exchange(board, 0, buildGetInfo(3), 2_000_100)[0]!);
    const codes = parseData(df, info, 9);
    const expected = synthOhms(12, 12, 8_100 / WAVE_REFERENCE_INTERVAL_US).map((v) => encodeResistance(v));
    expect(Array.from(codes)).toEqual(Array.from(expected));
    // Status reports active acquisition and owner USB1.
    const statusFrames = exchange(board, 0, buildGetStatus(4), 2_100_000);
    expect(statusFrames[0]!.kind).toBe(T_STATUS);
    expect(parseStatus(statusFrames[0]!)).toMatchObject({ boot: 123, state: 1, owner: 1, mode: 2, sent: 1 });
  });

  it('enforces caps and rate limits, refuses on the other port, and preserves sessions', () => {
    const board = makeL1Sim();
    // USB2 max 10 Hz.
    const tooFast = exchange(board, 1, buildStart(1, 123, 2, false, 1, 10001), 1_000_000);
    expect(parseAck(tooFast[0]!)).toMatchObject({ original: 2, result: 3 });
    expect(board.state).toBe('idle');
    // Accept at 10 Hz on USB2.
    const ok = exchange(board, 1, buildStart(2, 123, 2, false, 1, 10000), 1_000_000);
    expect(parseAck(ok[0]!)).toMatchObject({ result: 0, mhz: 10000 });
    expect(ok[0]!.sid).toBe(9);
    // USB1 cannot steal while USB2 owns it.
    const busy = exchange(board, 0, buildStart(3, 123, 2, false, 1, 10000), 1_010_000);
    expect(parseAck(busy[0]!)).toMatchObject({ result: 1 });
    // Wrong boot rejected.
    const badBoot = exchange(board, 1, buildStop(4, 9), 1_020_000);
    expect(parseAck(badBoot[0]!)).toMatchObject({ result: 0 });
    // Wrong sid PING -> BAD_SESSION.
    const pingBad = exchange(board, 1, buildPing(5, 10), 1_030_000);
    expect(parseAck(pingBad[0]!)).toMatchObject({ result: 2 });
    // Single reads are enabled; single sends mhz=0 even if request mhz != 0 rejected.
    const badSingle = exchange(board, 0, buildStart(6, 123, 2, true, 1, 10), 1_100_000);
    expect(parseAck(badSingle[0]!)).toMatchObject({ result: 6 });
    const single = exchange(board, 0, buildStart(7, 123, 2, true, 1, 0), 1_200_000);
    expect(parseAck(single[0]!)).toMatchObject({ result: 0, mhz: 0 });
    expect(single[0]!.sid).toBe(10);
    board.poll(1_201_000);
    const frames = new StreamParser().feed(board.takeOutput(0));
    expect(frames).toHaveLength(1);
    expect(frames[0]!.kind).toBe(T_DATA);
    expect(board.snapshot()).toMatchObject({ state: 'idle', sid: 0, lastStopReason: 'single_done' });
    // A second single read works after the automatic reset.
    const single2 = exchange(board, 0, buildStart(8, 123, 2, true, 1, 0), 1_300_000);
    expect(parseAck(single2[0]!)).toMatchObject({ result: 0 });
    board.poll(1_301_000);
    expect(new StreamParser().feed(board.takeOutput(0))).toHaveLength(1);
  });

  it('replays duplicate requests and never revives a retired START', () => {
    const board = makeL1Sim();
    const info1 = exchange(board, 0, buildGetInfo(1), 1_000_000);
    const info1b = exchange(board, 0, buildGetInfo(1), 1_000_001);
    expect(Array.from(info1b[0]!.payload)).toEqual(Array.from(info1[0]!.payload));
    const startBytes = encodeFrame(buildStart(5, 123, 2, false, 1, 10000));
    board.feed(0, startBytes, 2_000_000);
    const ack1 = new StreamParser().feed(board.takeOutput(0));
    expect(parseAck(ack1[0]!)).toMatchObject({ result: 0 });
    const sid = ack1[0]!.sid;
    const stop = exchange(board, 0, buildStop(6, sid), 2_100_000);
    expect(parseAck(stop[0]!)).toMatchObject({ result: 0 });
    expect(board.state).toBe('idle');
    // Retry the identical START after STOP -> cached ACK returned, no session revival.
    board.feed(0, startBytes, 2_200_000);
    const retry = new StreamParser().feed(board.takeOutput(0));
    expect(parseAck(retry[0]!)).toMatchObject({ result: 0 });
    expect(board.state).toBe('idle');
    expect(board.startCount).toBe(1);
    // Same seq different content -> BAD_ARGUMENT without acting.
    const bogus = encodeFrame(buildPing(5, 0));
    const dup = new StreamParser().feed(board.process(0, bogus, 2_300_000));
    expect(parseAck(dup[0]!)).toMatchObject({ result: 6 });
  });

  it('stops the session after 2 s without matching PING and reports fault', () => {
    const board = makeL1Sim();
    exchange(board, 0, buildStart(1, 123, 2, false, 1, 10000), 1_000_000);
    board.poll(1_500_000);
    board.takeOutput(0); // discard scheduled DATA queued before the pin
    const ping = exchange(board, 0, buildPing(2, 9), 1_600_000);
    expect(parseAck(ping[0]!)).toMatchObject({ result: 0, original: 4 });
    board.poll(3_000_000);
    expect(board.state).toBe('continuous');
    board.poll(3_700_000);
    expect(board.snapshot()).toMatchObject({ state: 'idle', sid: 0 });
    expect(board.fault).toBe(2);
    expect(board.lastStopReason).toBe('heartbeat_timeout');
  });

  it('injects dropped DATA frames with a real sequence gap', () => {
    const board = makeL1Sim();
    exchange(board, 0, buildStart(1, 123, 2, false, 1, 10000), 1_000_000);
    board.poll(1_100_000);
    const f0 = new StreamParser().feed(board.takeOutput(0));
    expect(f0[0]!.seq).toBe(0);
    board.dropNextFrames(1);
    board.poll(1_200_000);
    expect(new StreamParser().feed(board.takeOutput(0))).toHaveLength(0);
    board.poll(1_300_000);
    const f1 = new StreamParser().feed(board.takeOutput(0));
    expect(f1[0]!.seq).toBe(2);
    expect(board.snapshot()).toMatchObject({ sent: 2, acquired: 3, dropped: 1 });
  });

  it('serves MCU temperature only when declared and supports invalid/stale states', () => {
    const board = makeL1Sim();
    const info = parseInfo(exchange(board, 0, buildGetInfo(1), 1_000_000)[0]!);
    board.poll(2_000_000);
    const frames = exchange(board, 0, buildGetTemp(2), 2_000_100);
    expect(frames[0]!.kind).toBe(T_TEMP);
    const parsed = parseTemp(frames[0]!, info, 2, 1, 0);
    expect(parsed.values[0]).toMatchObject({ sourceId: 1, status: 0, value: 4230 });
    expect(parsed.values[0]!.sampleUs).toBe(2_000_000);
    board.setTemperature(1, { status: 2 });
    const inv = parseTemp(exchange(board, 0, buildGetTemp(3), 2_100_000)[0]!, info, 3, 1, 0);
    expect(inv.values[0]).toMatchObject({ status: 2, value: null, sampleUs: null });
    const noTemp = makeL1Sim({ withTemp: false });
    expect(exchange(noTemp, 0, buildGetTemp(1), 1_000_000)).toHaveLength(0);
  });

  it('runs SIM 32x32 bidirectional single acquisitions with START_DIR', () => {
    const board = makeSim32();
    const info = parseInfo(exchange(board, 0, buildGetInfo(1), 500_000)[0]!);
    expect(info).toMatchObject({ model: 0xff01, rows: 32, cols: 32, mapId: 9, maxAcqMhz: 10000, maxPortMhz: 10000, caps: 3, firmwareVersion: null });
    expect(info.bidir).toMatchObject({ flags: 3, portCount: 64, profileId: 11, profileRev: 7 });
    for (const dir of [DIR_FWD, DIR_REV]) {
      const seq = dir === DIR_FWD ? 2 : 4;
      const ack = exchange(board, 0, buildStartDir(seq, 123, 2, true, 1, 0, 9, 11, 7, dir), 1_000_000);
      expect(parseAck(ack[0]!)).toMatchObject({ result: 0, mhz: 0 });
      const sid = ack[0]!.sid;
      board.poll(1_001_000);
      const data = new StreamParser().feed(board.takeOutput(0));
      expect(data).toHaveLength(1);
      expect(data[0]).toMatchObject({ kind: T_DATA, sid });
      const codes = parseData(data[0]!, info, sid);
      expect(codes).toHaveLength(1024);
      expect(Array.from(codes.slice(0, 8)).every((c) => c >= 0 && c <= 65000)).toBe(true);
    }
    expect(board.startCount).toBe(2);
    // 2x3 fixture returns exact row-major codes in both directions.
    const fx = makeBidirFixture('2x3');
    const fxInfo = parseInfo(exchange(fx, 0, buildGetInfo(1), 100_000)[0]!);
    for (const [index, dir] of [DIR_FWD, DIR_REV].entries()) {
      const ack = exchange(fx, 0, buildStartDir(2 + index * 2, 123, 2, true, 1, 0, 9, 11, 7, dir), 200_000);
      fx.poll(201_000);
      const data = new StreamParser().feed(fx.takeOutput(0));
      expect(Array.from(parseData(data[0]!, fxInfo, ack[0]!.sid))).toEqual([101, 102, 103, 201, 202, 203]);
    }
    // Plain START on a bidirectional board must not silently start (docs); START_DIR required.
    const plain = exchange(board, 0, buildStart(9, 123, 2, true, 1, 0), 2_000_000);
    expect(parseAck(plain[0]!).result).not.toBe(0);
  });
});
