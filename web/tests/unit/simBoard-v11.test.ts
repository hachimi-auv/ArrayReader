import { describe, it, expect } from 'vitest';
import {
  StreamParser, encodeFrame, buildGetInfo, buildGetStatus, buildStart, buildStartProfile, buildGetProfileStatus,
  buildStop, buildPing, parseInfo, parseAck, parseStatus, parseProfileStatus, parseData, parseStartProfilePayload,
  canUseProfiles, identityGate, profileEntries, effectiveMaxMhz, checkProfileStart,
  T_ACK, T_INFO, T_STATUS, T_DATA, T_PROFILE_STATUS, T_START_PROFILE, T_GET_PROFILE_STATUS, TLV_IDENTITY, TLV_PROFILES,
  ROLE_USB, ROLE_UART, MODE_B, MODE_P2, MODE_F, MODE_U, MODEL_L1, TARGET_H750, TARGET_H743,
  IDENTITY_UNVERIFIED, IDENTITY_CONSISTENT, IDENTITY_CONFLICT,
  ACK_OK, ACK_BUSY, ACK_BAD_SESSION, ACK_RATE_LIMIT, ACK_UNSUPPORTED, ACK_NOT_READY, ACK_BAD_ARGUMENT,
  type Frame, type Info
} from '../../src/core/protocol';
import {
  SimBoard, makeL1Sim, makeL1V11Sim, makeL1Legacy102Sim, makeSim32, uidFromText, SIM_VECTOR_UID,
  SIM_FIXED_PROFILES, SIM_PROFILE_TABLE_VERSION, type SimProfileTableFault
} from '../../src/core/sim/simBoard';

// Expected wire bytes copied from the frozen public vectors 1.1.0 (82 cases / 140 frames).
// 期望字节取自公共向量 1.1.0（82 用例/140 帧），测试自带副本，不依赖 web 目录外文件。
const V: Record<string, string> = {
  infoH743: 'A55A0181CF0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C000100010020A1070020A10700070000000105312E312E30020756312D6D696E69030A0120A107000220A107002005010101E803220C0102020100085004032001002374010701000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C700000502040448E80100F01E000038C700000602020490D00300500F000038C700000702010020A107008007000038C700004CD0',
  infoH750: 'A55A0181CF0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C000100010020A1070020A10700070000000105312E312E30020756312D6D696E69030A0120A107000220A107002005010101E803220C0101010180005004032001002374010701000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C700000502040448E80100F01E000038C700000602020490D00300500F000038C700000702010020A107008007000038C70000A0CA',
  infoUart: 'A55A01816F0000000100000064000000010201000123456789ABCDEF123456787B0000000C000C000100010020A1070010270000030000000105312E312E30020756312D6D696E69030A011027000002102700002005010101E803220C0102020100085004032001002314010101000102200410270000B0F9000038C70000180D',
  infoExpUsb: 'A55A0181EF0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C0001000100CCA01C00CCA01C00070000000105312E312E30020756312D6D696E69030A0120A107000220A107002005010101E803220C0102020100085004032001002394010901000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C700000502040448E80100F01E000038C700000602020490D00300500F000038C700000702010020A107008007000038C7000008030102F9E20E00D8030000B036000009040103CCA01C00EC010000B0360000459B',
  infoExpUart: 'A55A01816F0000000100000064000000010201000123456789ABCDEF123456787B0000000C000C0001000100CCA01C0010270000030000000105312E312E30020756312D6D696E69030A011027000002102700002005010101E803220C0102020100085004032001002314010101000102200410270000B0F9000038C70000D3C9',
  infoUnknown: 'A55A0181CF0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C000100010020A1070020A10700070000000105312E312E30020756312D6D696E69030A0120A107000220A107002005010101E803220C0102000000000000000001002374010701000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C700000502040448E80100F01E000038C700000602020490D00300500F000038C700000702010020A107008007000038C70000A362',
  infoConflict: 'A55A0181CF0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C000100010020A1070020A10700070000000105312E312E30020756312D6D696E69030A0120A107000220A107002005010101E803220C0102010280005004032001002374010701000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C700000502040448E80100F01E000038C700000602020490D00300500F000038C700000702010020A107008007000038C70000E1CA',
  legInfoUsb: 'A55A01814B0000000100000000000000010101000123456789ABCDEF123456787B0000000C000C000100010020A1070020A10700070000000105312E302E32020756312D6D696E69030A0120A107000220A107002005010101E803E2B0',
  legInfoUart: 'A55A01814B0000000100000000000000010201000123456789ABCDEF123456787B0000000C000C000100010020A1070010270000030000000105312E302E32020756312D6D696E69030A011027000002102700002005010101E803DCB6',
  ceilInfoUsb100k: 'A55A01819F0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C0001000100A0860100A0860100070000000105312E312E30020756312D6D696E69030A01A086010002A08601002005010101E803220C0102020100085004032001002344010401000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C70000CB1A',
  ceilInfoUsbAcq100k: 'A55A01819F0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C0001000100A0860100A0860100070000000105312E312E30020756312D6D696E69030A01A086010002A08601002005010101E803220C0102020100085004032001002344010401000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C70000CB1A',
  ceilInfoUart5k: 'A55A01815F0000000100000064000000010201000123456789ABCDEF123456787B0000000C000C000100010020A1070088130000030000000105312E312E30020756312D6D696E69030A018813000002881300002005010101E803220C010202010008500403200100230401000100CD8B',
  ceilInfoUartAcq5k: 'A55A01815F0000000100000064000000010201000123456789ABCDEF123456787B0000000C000C00010001008813000088130000030000000105312E312E30020756312D6D696E69030A018813000002881300002005010101E803220C0102020100085004032001002304010001003B27',
  ceilInfoExp500k: 'A55A0181CF0000000100000064000000010101000123456789ABCDEF123456787B0000000C000C000100010020A1070020A10700070000000105312E312E30020756312D6D696E69030A0120A107000220A107002005010101E803220C0102020100085004032001002374010701000102200410270000B0F9000038C7000002020A04A8610000D04D000038C700000302080450C30000303E000038C7000004020504A0860100C026000038C700000502040448E80100F01E000038C700000602020490D00300500F000038C700000702010020A107008007000038C700004CD0',
  ackStartP2: 'A55A01800800090001000000E803000008000000A0860100F9FE',
  ackStartF: 'A55A01800800090001000000E803000008000000F9E20E00202F',
  ackStartU: 'A55A01800800090001000000E803000008000000CCA01C0050A9',
  ackFClosed: 'A55A01800800000001000000E80300000804000000000000DC6E',
  ackUnknownId: 'A55A01800800000001000000E80300000804000000000000DC6E',
  ackBadBoot: 'A55A01800800000001000000E80300000802000000000000F9CF',
  ackBadTableVer: 'A55A01800800000001000000E803000008060000000000003F0E',
  ackReserved: 'A55A01800800000001000000E803000008060000000000003F0E',
  ackWrongMhz: 'A55A01800800000001000000E803000008060000000000003F0E',
  ackUartId2: 'A55A01800800000001000000E80300000804000000000000DC6E',
  ackStartUartId1: 'A55A01800800090001000000E80300000800000010270000B5B6',
  ackBusyOther: 'A55A01800800000002000000D0070000080100000000000029EC',
  psIdle: 'A55A01892000000001000000E80300007B0000000100000000000000000000000000000000000000000000000000000007AA',
  psMalformedSid: 'A55A01800800050001000000E803000009060000000000007A49',
  ackCeilId7: 'A55A01800800000001000000E803000008030000000000009877',
  ackCeilId7WrongMhz: 'A55A01800800000001000000E803000008030000000000009877',
  ackCeilId4: 'A55A01800800090001000000E803000008000000A0860100F9FE',
  ackCeilUartId1: 'A55A01800800000001000000E803000008030000000000009877',
  statusCeilIdle: 'A55A01852400000002000000D00700007B000000000000000000000000000000000000000000000000000000000000000000000072E0',
  ackLegacyOver: 'A55A01800800000001000000E80300000203000000000000E4E6',
  ackLegacyOk: 'A55A01800800090001000000E803000002000000A0860100856F',
  statusTimeout: 'A55A0185240000000200000068881E007B00000003000002000000000000000000000000000000000000000000000000000000005C9B',
  statusLink: 'A55A01852400000002000000400600007B0000000300000300000000000000000000000000000000000000000000000000000000E77B',
  ackStopWrongOwner: 'A55A01800800090002000000D007000003020000000000005AE3',
  ackRestartTimeout: 'A55A018008000A0002000000508C1E0008000000A0860100C451',
  ackRestartLink: 'A55A018008000A0002000000D007000008000000A0860100D905',
  ackReplay: 'A55A01800800090001000000E803000008000000A0860100F9FE',
  ackSameSeqConflict: 'A55A01800800000001000000D00700000806000000000000201D',
  ackStopOk: 'A55A01800800090002000000D00700000300000000000000B983',
};

function hexToBytes(hex: string): Uint8Array {
  return Uint8Array.from(hex.match(/../g)!.map((x) => parseInt(x, 16)));
}
function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes).map((b) => b.toString(16).padStart(2, '0')).join('').toUpperCase();
}
interface Xchg { raw: Uint8Array; frames: Frame[]; }
function xchg(board: SimBoard, port: number, frame: Frame, nowUs: number): Xchg {
  const raw = board.process(port, encodeFrame(frame), nowUs);
  return { raw, frames: new StreamParser().feed(raw) };
}
function xchgHex(board: SimBoard, port: number, frame: Frame, nowUs: number): string {
  return bytesToHex(xchg(board, port, frame, nowUs).raw);
}
function infoOf(board: SimBoard, port = 0, seq = 1, nowUs = 100_000): Info {
  const out = xchg(board, port, buildGetInfo(seq), nowUs);
  expect(out.frames).toHaveLength(1);
  expect(out.frames[0]!.kind).toBe(T_INFO);
  return parseInfo(out.frames[0]!);
}
function ackOf(board: SimBoard, port: number, frame: Frame, nowUs: number) {
  const out = xchg(board, port, frame, nowUs);
  expect(out.frames).toHaveLength(1);
  expect(out.frames[0]!.kind).toBe(T_ACK);
  return { frame: out.frames[0]!, ack: parseAck(out.frames[0]!), rawHex: bytesToHex(out.raw) };
}
function startP2(board: SimBoard, port = 0, seq = 1, id = 4, nowUs = 1000) {
  return ackOf(board, port, buildStartProfile(seq, board.boot, SIM_PROFILE_TABLE_VERSION, id, SIM_FIXED_PROFILES[id - 1]!.actualMhz), nowUs);
}
function dataFrames(board: SimBoard, port = 0): Frame[] {
  return new StreamParser().feed(board.takeOutput(port));
}

describe('makeL1V11Sim: INFO identity/profiles byte-exact against public vectors', () => {
  it('default is H743VI consistent, flash 2048, 7 USB profiles / UART id1, vector-exact INFO', () => {
    const board = makeL1V11Sim();
    expect(xchgHex(board, 0, buildGetInfo(1), 100)).toBe(V.infoH743);
    expect(xchgHex(board, 1, buildGetInfo(1), 100)).toBe(V.infoUart);
    const info = infoOf(board, 0, 1, 100);
    expect(info).toMatchObject({ model: MODEL_L1, role: ROLE_USB, firmwareVersion: '1.1.0', hardwareVersion: 'V1-mini', boot: 123, rows: 12, cols: 12, fmt: 1, mapId: 1, maxAcqMhz: 500000, maxPortMhz: 500000, caps: 7 });
    expect(info.uid).toEqual(SIM_VECTOR_UID);
    expect(info.uidHex).toBe('0123456789ABCDEF12345678');
    expect(info.identity).toEqual({ format: 1, target: TARGET_H743, observed: 2, status: IDENTITY_CONSISTENT, flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1 });
    expect(info.identityPresent).toBe(true);
    expect(info.identityProblem).toBe('');
    expect(info.profileTable).not.toBeNull();
    expect(info.profileTable).toMatchObject({ format: 1, count: 7, version: 1 });
    expect(info.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(info.profileTableProblem).toBe('');
    expect(info.modeTable).toEqual([{ mode: 1, mhz: 500000 }, { mode: 2, mhz: 500000 }]);
    expect(info.tempSources).toEqual([{ sourceId: 1, kind: 1, periodMs: 1000 }]);
    expect(identityGate(info)).toMatchObject({ code: 'ok', canStart: true, canUseProfiles: true, legacy: false });
    expect(canUseProfiles(info)).toBe(true);
    expect(profileEntries(info)).toHaveLength(7);
    expect(effectiveMaxMhz(info)).toBe(500000);
    const uart = infoOf(board, 1, 1, 100);
    expect(uart).toMatchObject({ role: ROLE_UART, maxAcqMhz: 500000, maxPortMhz: 10000, caps: 3 });
    expect(uart.profileTable!.entries.map((e) => e.id)).toEqual([1]);
    expect(uart.modeTable).toEqual([{ mode: 1, mhz: 10000 }, { mode: 2, mhz: 10000 }]);
    expect(canUseProfiles(uart)).toBe(true);
    expect(uart.uid).toEqual(info.uid);
    expect(uart.identity).toEqual(info.identity);
    // Snapshot mirrors identity and per-role announcement. / 快照同步身份与按角色档表。
    const snap = board.snapshot();
    expect(snap.identity).toEqual(info.identity);
    expect(snap.effectiveMaxMhz).toEqual({ 1: 500000, 2: 10000 });
    expect(snap.profileTable[1]!.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(snap.profileTable[2]!.map((e) => e.id)).toEqual([1]);
    expect(snap).toMatchObject({ state: 'idle', ownerRole: null, sid: 0, profileId: 0, profileN: 0, matricesTotal: 0, discardedGroups: 0, invalidPoints: 0, maxConvertUs: 0, catchUpFrames: 0, backlogDropped: 0 });
    expect(makeL1V11Sim().snapshot()).toMatchObject({ txHighWater: 0, invalidFrame: 0, matricesTotal: 0 });
  });

  it('H750VB consistent target=1 / flash 128 matches vector bytes', () => {
    const board = makeL1V11Sim({ target: TARGET_H750, observed: 1, identityStatus: IDENTITY_CONSISTENT, flashKiB: 128 });
    expect(xchgHex(board, 0, buildGetInfo(1), 100)).toBe(V.infoH750);
    const info = infoOf(board, 0, 1, 100);
    expect(info.identity).toEqual({ format: 1, target: TARGET_H750, observed: 1, status: IDENTITY_CONSISTENT, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 });
    expect(info.firmwareVersion).toBe('1.1.0');
    expect(identityGate(info)).toMatchObject({ code: 'ok', canStart: true, canUseProfiles: true });
  });

  it('experimental build announces USB 1..9 and raises maxAcq/USB ceiling; UART stays id1', () => {
    const board = makeL1V11Sim({ experimental: true });
    expect(xchgHex(board, 0, buildGetInfo(1), 100)).toBe(V.infoExpUsb);
    expect(xchgHex(board, 1, buildGetInfo(1), 100)).toBe(V.infoExpUart);
    const usb = infoOf(board, 0, 1, 100);
    expect(usb).toMatchObject({ maxAcqMhz: 1876172, maxPortMhz: 1876172, caps: 7 });
    expect(usb.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(usb.modeTable).toEqual([{ mode: 1, mhz: 500000 }, { mode: 2, mhz: 500000 }]);
    expect(usb.profileTable!.entries[7]).toEqual({ id: 8, mode: MODE_F, n: 1, flags: 2, actualMhz: 975609, spanUs: 984, integNs: 14000 });
    expect(usb.profileTable!.entries[8]).toEqual({ id: 9, mode: MODE_U, n: 1, flags: 3, actualMhz: 1876172, spanUs: 492, integNs: 14000 });
    const uart = infoOf(board, 1, 1, 100);
    expect(uart).toMatchObject({ maxAcqMhz: 1876172, maxPortMhz: 10000, caps: 3 });
    expect(uart.profileTable!.entries.map((e) => e.id)).toEqual([1]);
    expect(uart.modeTable).toEqual([{ mode: 1, mhz: 10000 }, { mode: 2, mhz: 10000 }]);
  });

  it('unverified identity and conflict identity match vectors and close the gate', () => {
    const unknown = makeL1V11Sim({ target: 2, observed: 0, identityStatus: 0, flashKiB: 0 });
    expect(xchgHex(unknown, 0, buildGetInfo(1), 100)).toBe(V.infoUnknown);
    const uInfo = infoOf(unknown, 0, 1, 100);
    expect(uInfo.identity).toEqual({ format: 1, target: 2, observed: 0, status: IDENTITY_UNVERIFIED, flashKiB: 0, devId: 0, revId: 0, layoutId: 1 });
    expect(uInfo.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(identityGate(uInfo)).toMatchObject({ code: 'unverified', canStart: false, canUseProfiles: false });
    expect(unknown.isReady()).toBe(false);
    expect(unknown.snapshot().profileTable[1]!.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    // Deriving defaults from observed alone also yields the vector bytes. / 仅给 observed 也推导一致。
    const unknown2 = makeL1V11Sim({ observed: 0 });
    expect(xchgHex(unknown2, 0, buildGetInfo(1), 100)).toBe(V.infoUnknown);
    const conflict = makeL1V11Sim({ target: 2, observed: 1, identityStatus: 2, flashKiB: 128 });
    expect(xchgHex(conflict, 0, buildGetInfo(1), 100)).toBe(V.infoConflict);
    const cInfo = infoOf(conflict, 0, 1, 100);
    expect(cInfo.identity).toEqual({ format: 1, target: 2, observed: 1, status: IDENTITY_CONFLICT, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 });
    expect(identityGate(cInfo)).toMatchObject({ code: 'conflict', canStart: false, canUseProfiles: false });
    expect(conflict.isReady()).toBe(false);
    const conflict2 = makeL1V11Sim({ observed: 1, flashKiB: 128 });
    expect(xchgHex(conflict2, 0, buildGetInfo(1), 100)).toBe(V.infoConflict);
  });

  it('down-rated ceilings clamp header, old tag3 and profile table exactly like vectors', () => {
    const usb100k = makeL1V11Sim({ maxAcqMhz: 100000, usbMaxMhz: 100000, uartMaxMhz: 10000 });
    expect(xchgHex(usb100k, 0, buildGetInfo(1), 100)).toBe(V.ceilInfoUsb100k);
    expect(infoOf(usb100k, 0, 1, 100).profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4]);
    const acqBelow = makeL1V11Sim({ maxAcqMhz: 100000, usbMaxMhz: 500000, uartMaxMhz: 10000 });
    expect(xchgHex(acqBelow, 0, buildGetInfo(1), 100)).toBe(V.ceilInfoUsbAcq100k);
    expect(acqBelow.snapshot().effectiveMaxMhz).toEqual({ 1: 100000, 2: 10000 });
    const uart5k = makeL1V11Sim({ uartMaxMhz: 5000 });
    expect(xchgHex(uart5k, 1, buildGetInfo(1), 100)).toBe(V.ceilInfoUart5k);
    expect(infoOf(uart5k, 1, 1, 100).profileTable).toMatchObject({ count: 0, entries: [] });
    expect(infoOf(uart5k, 1, 1, 100).profileTableProblem).toBe('');
    const uartAcq5k = makeL1V11Sim({ maxAcqMhz: 5000, usbMaxMhz: 500000, uartMaxMhz: 10000 });
    expect(xchgHex(uartAcq5k, 1, buildGetInfo(1), 100)).toBe(V.ceilInfoUartAcq5k);
    const exp500k = makeL1V11Sim({ experimental: true, maxAcqMhz: 500000, usbMaxMhz: 500000, uartMaxMhz: 10000 });
    expect(xchgHex(exp500k, 0, buildGetInfo(1), 100)).toBe(V.ceilInfoExp500k);
    expect(infoOf(exp500k, 0, 1, 100).profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  });

  it('profileIds subset / empty table / tableVersion zero / raw table overrides', () => {
    const subset = makeL1V11Sim({ profileIds: [1, 4] });
    const sInfo = infoOf(subset);
    expect(sInfo.profileTable!.entries.map((e) => e.id)).toEqual([1, 4]);
    expect(canUseProfiles(sInfo)).toBe(true);
    expect(subset.snapshot().profileTable[1]!.map((e) => e.id)).toEqual([1, 4]);
    expect(subset.snapshot().profileTable[2]!.map((e) => e.id)).toEqual([1]);
    const empty = makeL1V11Sim({ profileIds: [] });
    const eInfo = infoOf(empty);
    expect(eInfo.profileTable).toEqual({ format: 1, count: 0, version: 1, entries: [] });
    expect(eInfo.profileTablePresent).toBe(true);
    expect(eInfo.profileTableProblem).toBe('');
    expect(identityGate(eInfo)).toMatchObject({ code: 'ok', canStart: true, canUseProfiles: false });
    const zeroVer = makeL1V11Sim({ tableVersion: 0 });
    expect(infoOf(zeroVer).profileTableProblem).toBe('zero_table_version');
    expect(canUseProfiles(infoOf(zeroVer))).toBe(false);
    // span == period is legal for hosts (64-bit product == 1e9); span > period rejected.
    const equalTable = hexToBytes('0101010004020504A08601001027000038C70000');
    const equal = makeL1V11Sim({ profileTableRaw: equalTable });
    const eqInfo = infoOf(equal);
    expect(eqInfo.profileTableProblem).toBe('');
    expect(eqInfo.profileTable!.entries).toHaveLength(1);
    expect(eqInfo.profileTable!.entries[0]!.spanUs).toBe(10000);
    expect(canUseProfiles(eqInfo)).toBe(true);
    const overTable = hexToBytes('0101010004020504A08601001127000038C70000');
    expect(infoOf(makeL1V11Sim({ profileTableRaw: overTable })).profileTableProblem).toBe('span_exceeds_period');
    const u64Table = hexToBytes('010101000402050400CA9A3B0500000000000000');
    expect(infoOf(makeL1V11Sim({ profileTableRaw: u64Table })).profileTableProblem).toBe('span_exceeds_period');
  });

  it('synthetic table faults are rejected with the exact parser reason codes', () => {
    const cases: Array<[SimProfileTableFault, string]> = [
      ['truncated_prefix', 'truncated_prefix'],
      ['entry_length_mismatch', 'entry_length_mismatch'],
      ['zero_table_version', 'zero_table_version'],
      ['duplicate_profile_id', 'duplicate_profile_id'],
      ['unknown_mode', 'unknown_mode'],
      ['unknown_feature_bits', 'unknown_feature_bits'],
      ['zero_actual_mhz', 'zero_actual_mhz'],
      ['zero_n', 'zero_n'],
      ['span_exceeds_period', 'span_exceeds_period'],
      ['zero_span', 'zero_span'],
      ['experimental_profile_missing_flag', 'experimental_profile_missing_flag'],
      ['u_missing_experimental_flag', 'experimental_profile_missing_flag']
    ];
    for (const [fault, reason] of cases) {
      const board = makeL1V11Sim({ profileTableFault: fault });
      const info = infoOf(board);
      expect(info.profileTablePresent, fault).toBe(true);
      expect(info.profileTable, fault).toBeNull();
      expect(info.profileTableProblem, fault).toBe(reason);
      expect(canUseProfiles(info), fault).toBe(false);
      expect(identityGate(info), fault).toMatchObject({ code: 'ok', canStart: true });
      // Damaged table never unlocks new commands; legacy B/P2 stays usable on the board.
      // 损坏档表不解锁新命令；板端旧 B/P2 仍可采集。
      const legacy = ackOf(board, 0, buildStart(5, 123, MODE_P2, false, 1, 10000), 1_000_000);
      expect(legacy.ack.result, fault).toBe(ACK_OK);
    }
    const uartF = infoOf(makeL1V11Sim({ profileTableFault: 'uart_lists_f_u' }), 1);
    expect(uartF.profileTableProblem).toBe('F_U_not_allowed_on_uart');
    expect(infoOf(makeL1V11Sim({ profileTableFault: 'uart_lists_f_u' }), 0).profileTableProblem).toBe('');
    const uartId2 = infoOf(makeL1V11Sim({ profileTableFault: 'non_id1_profile_on_uart' }), 1);
    expect(uartId2.profileTableProblem).toBe('non_id1_profile_on_uart');
    const emptyFault = infoOf(makeL1V11Sim({ profileTableFault: 'empty' }));
    expect(emptyFault.profileTable).toEqual({ format: 1, count: 0, version: 1, entries: [] });
    expect(emptyFault.profileTableProblem).toBe('');
  });

  it('factory overrides: firstSid, boot, firmwareVersion, uid/name, layout, roles, app-version gate', () => {
    const first = makeL1V11Sim({ firstSid: 100 });
    const started = startP2(first, 0, 1, 4, 1000);
    expect(started.ack).toMatchObject({ original: T_START_PROFILE, result: ACK_OK, mhz: 100000 });
    expect(started.frame.sid).toBe(100);
    const booted = makeL1V11Sim({ boot: 77 });
    expect(infoOf(booted, 0, 9).boot).toBe(77);
    expect(ackOf(booted, 0, buildStartProfile(1, 123, 1, 4, 100000), 1000).ack.result).toBe(ACK_BAD_SESSION);
    expect(ackOf(booted, 0, buildStartProfile(2, 77, 1, 4, 100000), 1000).ack.result).toBe(ACK_OK);
    expect(infoOf(makeL1V11Sim({ firmwareVersion: '1.1.1' })).firmwareVersion).toBe('1.1.1');
    const older = infoOf(makeL1V11Sim({ firmwareVersion: '1.0.9' }));
    expect(older.firmwareVersion).toBe('1.0.9');
    expect(identityGate(older)).toMatchObject({ code: 'ok', canStart: true, canUseProfiles: false });
    const named = makeL1V11Sim({ name: 'L1-H743-A' });
    expect(named.uid).toEqual(uidFromText('L1-H743-A'));
    const namedB = makeL1V11Sim({ name: 'L1-H743-B' });
    expect(named.uid).not.toEqual(namedB.uid);
    const layout2 = makeL1V11Sim({ layoutId: 2 });
    const lInfo = infoOf(layout2, 0, 9);
    expect(lInfo.identity!.layoutId).toBe(2);
    expect(identityGate(lInfo)).toMatchObject({ code: 'layout_unsupported', canStart: false });
    expect(layout2.isReady()).toBe(false);
    expect(ackOf(layout2, 0, buildStartProfile(1, 123, 1, 4, 100000), 1000).ack.result).toBe(ACK_NOT_READY);
    const usbOnly = makeL1V11Sim({ roles: [1] });
    expect(usbOnly.ports).toHaveLength(1);
    expect(usbOnly.portIndexFor(1)).toBe(0);
    expect(usbOnly.portIndexFor(2)).toBeNull();
  });
});


describe('START_PROFILE 0x08 admission, ACK bytes and idempotency', () => {
  it('P2 100Hz x5: ACK byte-exact, sid 9, session snapshot and timing fields', () => {
    const board = makeL1V11Sim();
    const started = startP2(board, 0, 1, 4, 1000);
    expect(started.rawHex).toBe(V.ackStartP2);
    expect(started.ack).toEqual({ original: T_START_PROFILE, result: ACK_OK, reserved: 0, mhz: 100000 });
    expect(started.frame.sid).toBe(9);
    expect(started.frame.seq).toBe(1);
    expect(started.frame.us).toBe(1000);
    expect(board.snapshot()).toMatchObject({
      state: 'continuous', ownerRole: ROLE_USB, sid: 9, mode: MODE_P2, mhz: 100000, fault: 0,
      profileId: 4, profileN: 5, profileFlags: 4, tableVersion: 1, spanUs: 9920, integNs: 51000,
      starts: 1, acquired: 0, sent: 0, lastStopReason: ''
    });
    expect(board.profileStatusSnapshot()).toMatchObject({ boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000, matricesTotal: 0, discardedGroups: 0, invalidPoints: 0, maxConvertUs: 0 });
  });

  it('rejects every START_PROFILE error path with the contract order and vector ACK bytes', () => {
    // closed experimental F on official build -> UNSUPPORTED(4). / 正式构建 F 关闭。
    const official = makeL1V11Sim();
    const fClosed = ackOf(official, 0, buildStartProfile(1, 123, 1, 8, 975609), 1000);
    expect(fClosed.rawHex).toBe(V.ackFClosed);
    expect(fClosed.ack.result).toBe(ACK_UNSUPPORTED);
    expect(official.state).toBe('idle');
    expect(official.startCount).toBe(0);
    // unknown id 10 -> UNSUPPORTED(4), no nearest profile fallback. / 未知档 10 不取邻近。
    expect(xchgHex(makeL1V11Sim(), 0, buildStartProfile(1, 123, 1, 10, 100000), 1000)).toBe(V.ackUnknownId);
    // Each vector-exact error uses a fresh board with request seq 1, matching the public vector. / 每项用新板 seq1 对拍。
    // wrong boot -> BAD_SESSION(2). / boot 不符。
    expect(xchgHex(makeL1V11Sim(), 0, buildStartProfile(1, 124, 1, 4, 100000), 1000)).toBe(V.ackBadBoot);
    // table version 2 -> BAD_ARGUMENT(6). / 表版本不符。
    expect(xchgHex(makeL1V11Sim(), 0, buildStartProfile(1, 123, 2, 4, 100000), 1000)).toBe(V.ackBadTableVer);
    // reserved nonzero -> BAD_ARGUMENT(6). / 保留字节非零。
    const reservedFrame: Frame = { kind: T_START_PROFILE, sid: 0, seq: 1, us: 0, payload: hexToBytes('7B00000001000401A0860100') };
    expect(xchgHex(makeL1V11Sim(), 0, reservedFrame, 1000)).toBe(V.ackReserved);
    // mHz not exactly equal -> BAD_ARGUMENT(6). / 请求 mHz 不精确相等。
    expect(xchgHex(makeL1V11Sim(), 0, buildStartProfile(1, 123, 1, 4, 99999), 1000)).toBe(V.ackWrongMhz);
    // UART only profile 1; id 2 -> UNSUPPORTED(4), never silently downgraded. / UART 仅档1。
    expect(xchgHex(makeL1V11Sim(), 1, buildStartProfile(1, 123, 1, 2, 25000), 1000)).toBe(V.ackUartId2);
    // UART rejects experimental F/U even on experimental builds. / UART 拒绝实验档。
    const exp = makeL1V11Sim({ experimental: true });
    expect(ackOf(exp, 1, buildStartProfile(1, 123, 1, 8, 975609), 1000).ack.result).toBe(ACK_UNSUPPORTED);
    expect(ackOf(exp, 1, buildStartProfile(2, 123, 1, 9, 1876172), 1000).ack.result).toBe(ACK_UNSUPPORTED);
    // not ready: unverified and conflict -> NOT_READY(5), no sid/scan. / 未验证/冲突 NOT_READY。
    const unknown = makeL1V11Sim({ observed: 0 });
    const notReady = ackOf(unknown, 0, buildStartProfile(1, 123, 1, 4, 100000), 1000);
    expect(notReady.ack).toEqual({ original: T_START_PROFILE, result: ACK_NOT_READY, reserved: 0, mhz: 0 });
    expect(notReady.frame.sid).toBe(0);
    expect(unknown.snapshot()).toMatchObject({ state: 'idle', sid: 0, starts: 0 });
    expect(unknown.fault).toBe(0);
    const conflict = makeL1V11Sim({ observed: 1, flashKiB: 128 });
    expect(ackOf(conflict, 0, buildStartProfile(1, 123, 1, 4, 100000), 1000).ack.result).toBe(ACK_NOT_READY);
    // busy: other port owns the board -> BUSY(1), existing session untouched. / 另一口占用 BUSY。
    const busy = makeL1V11Sim();
    startP2(busy, 0, 1, 4, 1000);
    const busyAck = ackOf(busy, 1, buildStartProfile(2, 123, 1, 1, 10000), 2000);
    expect(busyAck.rawHex).toBe(V.ackBusyOther);
    expect(busyAck.ack.result).toBe(ACK_BUSY);
    expect(busy.snapshot()).toMatchObject({ state: 'continuous', ownerRole: ROLE_USB, sid: 9, profileId: 4, starts: 1 });
    // non-zero request sid -> BAD_ARGUMENT header sid echoes request sid. / 非零请求 sid。
    const sidFrame: Frame = { kind: T_START_PROFILE, sid: 5, seq: 7, us: 0, payload: hexToBytes('7B00000001000400A0860100') };
    const sidAck = ackOf(makeL1V11Sim(), 0, sidFrame, 1000);
    expect(sidAck.ack).toMatchObject({ original: T_START_PROFILE, result: ACK_BAD_ARGUMENT });
    expect(sidAck.frame.sid).toBe(5);
    // wrong payload length is dropped by the stream parser (no ACK/side effects). / 错误长度被解析器丢弃。
    const shortFrame: Frame = { kind: T_START_PROFILE, sid: 0, seq: 1, us: 0, payload: hexToBytes('7B00000001000400A08601') };
    const rawShort = makeL1V11Sim().process(0, encodeFrame(shortFrame), 1000);
    expect(rawShort).toHaveLength(0);
  });

  it('derated ceiling: RATE_LIMIT(3) beats wrong mHz, no side effects; within-limit profile starts', () => {
    const board = makeL1V11Sim({ maxAcqMhz: 100000, usbMaxMhz: 100000, uartMaxMhz: 10000 });
    const over = ackOf(board, 0, buildStartProfile(1, 123, 1, 7, 500000), 1000);
    expect(over.rawHex).toBe(V.ackCeilId7);
    expect(over.ack.result).toBe(ACK_RATE_LIMIT);
    expect(board.snapshot()).toMatchObject({ state: 'idle', ownerRole: null, sid: 0, starts: 0, fault: 0 });
    // Status after rejection is all-zero IDLE with no side effects (vector byte-exact). / 拒绝后状态无副作用。
    const status = xchg(board, 0, buildGetStatus(2), 2000);
    expect(bytesToHex(status.raw)).toBe(V.statusCeilIdle);
    expect(parseStatus(status.frames[0]!)).toMatchObject({ state: 0, owner: 0, mode: 0, fault: 0, acquired: 0, sent: 0, actualMhz: 0 });
    const wrongMhzBoard = makeL1V11Sim({ maxAcqMhz: 100000, usbMaxMhz: 100000, uartMaxMhz: 10000 });
    const overWrong = ackOf(wrongMhzBoard, 0, buildStartProfile(1, 123, 1, 7, 499999), 1000);
    expect(overWrong.rawHex).toBe(V.ackCeilId7WrongMhz);
    expect(overWrong.ack.result).toBe(ACK_RATE_LIMIT);
    // id4 (100 Hz) is within the 100 Hz ceiling and announced -> OK, sid 9. / 档4 在降额内可启动。
    expect(xchgHex(makeL1V11Sim({ maxAcqMhz: 100000, usbMaxMhz: 100000, uartMaxMhz: 10000 }), 0, buildStartProfile(1, 123, 1, 4, 100000), 1000)).toBe(V.ackCeilId4);
    const ok = ackOf(board, 0, buildStartProfile(3, 123, 1, 4, 100000), 1000);
    expect(ok.ack).toMatchObject({ result: ACK_OK, mhz: 100000 });
    expect(ok.frame.sid).toBe(9);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', ownerRole: ROLE_USB, profileId: 4, sid: 9 });
    // UART ceiling 5 Hz: profile 1 (10 Hz) is role-legal but over the effective limit -> RATE_LIMIT. / UART 降额。
    const uart = makeL1V11Sim({ uartMaxMhz: 5000 });
    const uartAck = ackOf(uart, 1, buildStartProfile(1, 123, 1, 1, 10000), 1000);
    expect(uartAck.rawHex).toBe(V.ackCeilUartId1);
    expect(uartAck.ack.result).toBe(ACK_RATE_LIMIT);
    expect(uart.snapshot()).toMatchObject({ state: 'idle', sid: 0, starts: 0 });
    // Old START is also rate-limited over the effective ceiling, and works within it (vector-exact). / 旧 START 同限。
    const legacyBoard = makeL1V11Sim({ maxAcqMhz: 100000, usbMaxMhz: 100000, uartMaxMhz: 10000 });
    const legacyOver = ackOf(legacyBoard, 0, buildStart(1, 123, MODE_P2, false, 1, 500000), 1000);
    expect(legacyOver.rawHex).toBe(V.ackLegacyOver);
    expect(legacyOver.ack.result).toBe(ACK_RATE_LIMIT);
    const legacyOkBoard = makeL1V11Sim({ maxAcqMhz: 100000, usbMaxMhz: 100000, uartMaxMhz: 10000 });
    const legacyOk = ackOf(legacyOkBoard, 0, buildStart(1, 123, MODE_P2, false, 1, 100000), 1000);
    expect(legacyOk.rawHex).toBe(V.ackLegacyOk);
    expect(legacyOk.ack).toMatchObject({ result: ACK_OK, mhz: 100000 });
    expect(legacyOk.frame.sid).toBe(9);
    // Experimental build derated to 500 Hz: F/U drop out and return RATE_LIMIT (not UNSUPPORTED). / 实验降额。
    const expCap = makeL1V11Sim({ experimental: true, maxAcqMhz: 500000, usbMaxMhz: 500000, uartMaxMhz: 10000 });
    expect(ackOf(expCap, 0, buildStartProfile(1, 123, 1, 8, 975609), 1000).ack.result).toBe(ACK_RATE_LIMIT);
    expect(ackOf(expCap, 0, buildStartProfile(2, 123, 1, 9, 1876172), 1000).ack.result).toBe(ACK_RATE_LIMIT);
    expect(ackOf(expCap, 0, buildStartProfile(3, 123, 1, 7, 500000), 1000).ack.result).toBe(ACK_OK);
    // Experimental UART derated to 5 Hz: id1 over limit -> RATE_LIMIT. / 实验 UART 降额。
    const expUart = makeL1V11Sim({ experimental: true, uartMaxMhz: 5000 });
    expect(ackOf(expUart, 1, buildStartProfile(1, 123, 1, 1, 10000), 1000).ack.result).toBe(ACK_RATE_LIMIT);
  });

  it('experimental F/U start ACK bytes match vectors; UART and default build close them', () => {
    const exp = makeL1V11Sim({ experimental: true });
    const f = ackOf(exp, 0, buildStartProfile(1, 123, 1, 8, 975609), 1000);
    expect(f.rawHex).toBe(V.ackStartF);
    expect(f.ack).toMatchObject({ result: ACK_OK, mhz: 975609 });
    expect(f.frame.sid).toBe(9);
    expect(exp.snapshot()).toMatchObject({ state: 'continuous', sid: 9, mode: MODE_F, mhz: 975609, profileId: 8, profileN: 1, profileFlags: 2 });
    const expU = makeL1V11Sim({ experimental: true });
    const u = ackOf(expU, 0, buildStartProfile(1, 123, 1, 9, 1876172), 1000);
    expect(u.rawHex).toBe(V.ackStartU);
    expect(u.ack).toMatchObject({ result: ACK_OK, mhz: 1876172 });
    expect(expU.snapshot()).toMatchObject({ state: 'continuous', sid: 9, mode: MODE_U, mhz: 1876172, profileId: 9, profileN: 1, profileFlags: 3 });
    const uartOne = ackOf(makeL1V11Sim(), 1, buildStartProfile(1, 123, 1, 1, 10000), 1000);
    expect(uartOne.rawHex).toBe(V.ackStartUartId1);
    expect(uartOne.ack).toMatchObject({ result: ACK_OK, mhz: 10000 });
    expect(uartOne.frame.sid).toBe(9);

  });

  it('replays identical retries, rejects same-seq conflicts, and retires old seq after STOP', () => {
    const board = makeL1V11Sim();
    const first = startP2(board, 0, 1, 4, 1000);
    expect(first.rawHex).toBe(V.ackStartP2);
    // Exact retry at a later time replays the original ACK bytes; no second prepare/start. / 幂等重放。
    const replay = ackOf(board, 0, buildStartProfile(1, 123, 1, 4, 100000), 2000);
    expect(replay.rawHex).toBe(V.ackReplay);
    expect(board.snapshot()).toMatchObject({ starts: 1, sid: 9, profileId: 4, state: 'continuous' });
    // Same seq, different content -> BAD_ARGUMENT(6), no restart. / 同 seq 异内容。
    const conflict = ackOf(board, 0, buildStartProfile(1, 123, 1, 7, 500000), 2000);
    expect(conflict.rawHex).toBe(V.ackSameSeqConflict);
    expect(conflict.ack.result).toBe(ACK_BAD_ARGUMENT);
    expect(board.snapshot()).toMatchObject({ starts: 1, sid: 9, profileId: 4, profileN: 5, state: 'continuous' });
    // STOP succeeds with ACK header sid = current sid; state returns idle; counters retained. / STOP。
    const stop = ackOf(board, 0, buildStop(2, 9), 2000);
    expect(stop.rawHex).toBe(V.ackStopOk);
    expect(stop.ack).toMatchObject({ original: 3, result: ACK_OK, mhz: 0 });
    expect(board.snapshot()).toMatchObject({ state: 'idle', ownerRole: null, sid: 0, profileId: 0, profileN: 0, stops: 1, lastStopReason: 'host_stop' });
    // Retry the accepted START seq long after STOP replays the old ACK and never revives the session. / 退休重放不复活。
    const retired = ackOf(board, 0, buildStartProfile(1, 123, 1, 4, 100000), 30_001_001);
    expect(retired.rawHex).toBe(V.ackStartP2);
    expect(board.snapshot()).toMatchObject({ state: 'idle', sid: 0, starts: 1, profileId: 0 });
    // A fresh seq starts a new session with the next sid (10). / 新 seq 才能再次启动。
    const fresh = ackOf(board, 0, buildStartProfile(3, 123, 1, 4, 100000), 30_002_000);
    expect(fresh.ack.result).toBe(ACK_OK);
    expect(fresh.frame.sid).toBe(10);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', sid: 10, starts: 2, profileId: 4 });
    // An old retired seq with different content is BAD_ARGUMENT, never a start. / 退休异内容拒绝。
    const retiredConflict = ackOf(board, 0, buildStartProfile(1, 123, 1, 7, 500000), 30_003_000);
    expect(retiredConflict.ack.result).toBe(ACK_BAD_ARGUMENT);
    expect(board.snapshot()).toMatchObject({ starts: 2, sid: 10 });
  });
});


describe('DATA groups: P2 N>1, F and U timing, counters and 0x89', () => {
  it('P2 id4 N=5: first frame only after span, t_us=group start, 144 R16 codes, matrices +N', () => {
    const board = makeL1V11Sim();
    startP2(board, 0, 1, 4, 1000);
    const info = infoOf(board, 0, 50, 1000);
    board.poll(10919);
    expect(dataFrames(board)).toHaveLength(0);
    board.poll(10920);
    const first = dataFrames(board);
    expect(first).toHaveLength(1);
    expect(first[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 0, us: 1000 });
    expect(first[0]!.payload).toHaveLength(288);
    const codes0 = parseData(first[0]!, info, 9);
    expect(codes0).toHaveLength(144);
    expect(Array.from(codes0).every((c) => c < 0xfffd)).toBe(true);
    expect(board.snapshot()).toMatchObject({ matricesTotal: 5, acquired: 1, sent: 1, maxConvertUs: 37 });
    board.poll(20919);
    expect(dataFrames(board)).toHaveLength(0);
    board.poll(20920);
    const second = dataFrames(board);
    expect(second).toHaveLength(1);
    expect(second[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 1, us: 11000 });
    expect(parseData(second[0]!, info, 9)).toHaveLength(144);
    expect(board.snapshot()).toMatchObject({ matricesTotal: 10, acquired: 2, sent: 2, maxConvertUs: 37, peakPollFrames: 1 });
    // STATUS counts output slots (2 frames), not internal matrices (10). / 旧 STATUS 按输出槽计数。
    const st = xchg(board, 0, buildGetStatus(51), 20920);
    expect(st.frames[0]!.kind).toBe(T_STATUS);
    expect(st.frames[0]!.sid).toBe(9);
    expect(parseStatus(st.frames[0]!)).toMatchObject({ state: 1, owner: 1, mode: MODE_P2, acquired: 2, sent: 2, actualMhz: 100000 });
    // 0x89 carries current sid, profile id/N/mHz and cumulative matrices. / 0x89 带当前会话与计数。
    const ps = xchg(board, 0, buildGetProfileStatus(52), 20920);
    expect(ps.frames).toHaveLength(1);
    expect(ps.frames[0]!.kind).toBe(T_PROFILE_STATUS);
    expect(ps.frames[0]!.sid).toBe(9);
    expect(ps.frames[0]!.payload).toHaveLength(32);
    const status = parseProfileStatus(ps.frames[0]!);
    expect(status).toMatchObject({ boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000, matricesTotal: 10, discardedGroups: 0, invalidPoints: 0, maxConvertUs: 37 });
    expect(status.txHighWater).toBeGreaterThanOrEqual(1);
    expect(parseStartProfilePayload(hexToBytes('7B00000001000400A0860100'))).toEqual({ boot: 123, tableVersion: 1, id: 4, reserved: 0, actualMhz: 100000 });
  });

  it('F id8 N=1: span 984us, period 1025us, 144 R16 codes, bipolar experimental metadata', () => {
    const exp = makeL1V11Sim({ experimental: true });
    const ack = ackOf(exp, 0, buildStartProfile(1, 123, 1, 8, 975609), 1000);
    expect(ack.rawHex).toBe(V.ackStartF);
    const info = infoOf(exp, 0, 50, 1000);
    exp.poll(1983);
    expect(dataFrames(exp)).toHaveLength(0);
    exp.poll(1984);
    let frames = dataFrames(exp);
    expect(frames).toHaveLength(1);
    expect(frames[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 0, us: 1000 });
    expect(parseData(frames[0]!, info, 9)).toHaveLength(144);
    exp.poll(3008);
    expect(dataFrames(exp)).toHaveLength(0);
    exp.poll(3009);
    frames = dataFrames(exp);
    expect(frames).toHaveLength(1);
    expect(frames[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 1, us: 2025 });
    expect(exp.snapshot()).toMatchObject({ profileId: 8, profileN: 1, mode: MODE_F, mhz: 975609, profileFlags: 2, matricesTotal: 2, acquired: 2, sent: 2, maxConvertUs: 12 });
    expect(checkProfileStart(info, { strategy: 'high-speed', profileId: 8, mhz: 975609, tableVersion: 1, experimentalAck: true })).toMatchObject({ ok: true, code: 'ok' });
    expect(checkProfileStart(info, { strategy: 'high-speed', profileId: 8, mhz: 975609, tableVersion: 1 }).code).toBe('experimental_required');
    expect(checkProfileStart(info, { strategy: 'high-speed', profileId: 8, mhz: 975608, tableVersion: 1, experimentalAck: true }).code).toBe('mhz_mismatch');
  });

  it('U id9 N=1: span 492us, period 533us, unipolar flag metadata, 144 R16 codes', () => {
    const exp = makeL1V11Sim({ experimental: true });
    const ack = ackOf(exp, 0, buildStartProfile(1, 123, 1, 9, 1876172), 1000);
    expect(ack.rawHex).toBe(V.ackStartU);
    const info = infoOf(exp, 0, 50, 1000);
    exp.poll(1491);
    expect(dataFrames(exp)).toHaveLength(0);
    exp.poll(1492);
    let frames = dataFrames(exp);
    expect(frames).toHaveLength(1);
    expect(frames[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 0, us: 1000 });
    expect(parseData(frames[0]!, info, 9)).toHaveLength(144);
    exp.poll(2024);
    expect(dataFrames(exp)).toHaveLength(0);
    exp.poll(2025);
    frames = dataFrames(exp);
    expect(frames).toHaveLength(1);
    expect(frames[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 1, us: 1533 });
    expect(exp.snapshot()).toMatchObject({ profileId: 9, profileN: 1, mode: MODE_U, mhz: 1876172, profileFlags: 3, matricesTotal: 2, sent: 2, maxConvertUs: 12 });
    expect(checkProfileStart(info, { strategy: 'extreme', profileId: 9, mhz: 1876172, tableVersion: 1, experimentalAck: true })).toMatchObject({ ok: true, code: 'ok' });
  });

  it('0x89: idle and malformed-sid responses are byte-exact; idle/stop/timeout fields follow vectors', () => {
    const fresh = makeL1V11Sim();
    expect(xchgHex(fresh, 0, buildGetProfileStatus(1), 1000)).toBe(V.psIdle);
    const idle = parseProfileStatus(xchg(fresh, 0, buildGetProfileStatus(1), 1000).frames[0]!);
    expect(idle).toEqual({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0, matricesTotal: 0, discardedGroups: 0, invalidPoints: 0, txHighWater: 0, maxConvertUs: 0 });
    const malformed: Frame = { kind: T_GET_PROFILE_STATUS, sid: 5, seq: 1, us: 0, payload: new Uint8Array(0) };
    expect(xchgHex(makeL1V11Sim(), 0, malformed, 1000)).toBe(V.psMalformedSid);
    // Idle 0x89 after INFO/traffic may show a non-zero TX high-water (control frames), but no session fields.
    const idleAfter = parseProfileStatus(xchg(fresh, 0, buildGetProfileStatus(2), 2000).frames[0]!);
    expect(idleAfter).toMatchObject({ id: 0, n: 0, actualMhz: 0, matricesTotal: 0, discardedGroups: 0, invalidPoints: 0 });
    // Legacy continuous path: id=0, N=1, actual mHz, header sid=9. / 旧连续路径。
    const legacy = makeL1V11Sim();
    ackOf(legacy, 0, buildStart(1, 123, MODE_P2, false, 1, 500000), 1000);
    const legacyPs = xchg(legacy, 0, buildGetProfileStatus(2), 2000);
    expect(legacyPs.frames[0]!.sid).toBe(9);
    expect(parseProfileStatus(legacyPs.frames[0]!)).toMatchObject({ id: 0, n: 1, actualMhz: 500000, matricesTotal: 0, maxConvertUs: 0 });
    // Legacy single: id=0, N=1, actual 0 while active, then all zeros idle. / 旧单次。
    const single = makeL1V11Sim();
    ackOf(single, 0, buildStart(1, 123, MODE_P2, true, 1, 0), 1000);
    expect(xchg(single, 0, buildGetProfileStatus(2), 1500).frames[0]!.sid).toBe(9);
    expect(parseProfileStatus(xchg(single, 0, buildGetProfileStatus(2), 1500).frames[0]!)).toMatchObject({ id: 0, n: 1, actualMhz: 0 });
    single.poll(2000);
    expect(new StreamParser().feed(single.takeOutput(0))).toHaveLength(1);
    expect(xchg(single, 0, buildGetProfileStatus(3), 2000).frames[0]!.sid).toBe(0);
    expect(single.snapshot()).toMatchObject({ state: 'idle', sid: 0, lastStopReason: 'single_done' });
    // After STOP: id/N/mHz cleared, header sid 0, cumulative counters retained. / STOP 后保留计数。
    const stopped = makeL1V11Sim();
    startP2(stopped, 0, 1, 4, 1000);
    stopped.poll(10920);
    expect(dataFrames(stopped)).toHaveLength(1);
    ackOf(stopped, 0, buildStop(2, 9), 11000);
    const afterStop = parseProfileStatus(xchg(stopped, 0, buildGetProfileStatus(3), 12000).frames[0]!);
    expect(afterStop).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0, matricesTotal: 5, discardedGroups: 0, invalidPoints: 0, maxConvertUs: 37 });
    expect(xchg(stopped, 0, buildGetProfileStatus(4), 12000).frames[0]!.sid).toBe(0);
    // After heartbeat timeout: same cleared fields, counters retained, header sid 0. / 心跳超时后保留计数。
    const timedOut = makeL1V11Sim();
    startP2(timedOut, 0, 1, 4, 1000);
    timedOut.poll(10920);
    expect(dataFrames(timedOut)).toHaveLength(1);
    const timeoutPs = xchg(timedOut, 0, buildGetProfileStatus(2), 2_001_000);
    expect(timeoutPs.frames[0]!.sid).toBe(0);
    expect(parseProfileStatus(timeoutPs.frames[0]!)).toMatchObject({ id: 0, n: 0, actualMhz: 0, matricesTotal: 5, discardedGroups: 0, invalidPoints: 0, maxConvertUs: 37 });
    expect(timedOut.snapshot()).toMatchObject({ state: 'fault', fault: 2, sid: 0, ownerRole: null, lastStopReason: 'heartbeat_timeout' });
  });

  it('0x09 is read-only: any role may query, heartbeat lease not renewed, counters not changed', () => {
    const board = makeL1V11Sim();
    startP2(board, 0, 1, 4, 1000);
    board.poll(10920);
    expect(dataFrames(board)).toHaveLength(1);
    // Advance and drain all due frames first so only the diagnostic call could change counters.
    // 先补发到 1.5 s 前并排空输出，确保只有诊断调用可能改变计数。
    board.poll(1_499_999);
    dataFrames(board);
    const before = board.snapshot();
    // Query from the non-owner port at 1.5 s; it must succeed and carry the owner sid. / 非 owner 口可查询。
    const other = xchg(board, 1, buildGetProfileStatus(1), 1_500_000);
    expect(other.frames).toHaveLength(1);
    expect(other.frames[0]!.sid).toBe(9);
    expect(parseProfileStatus(other.frames[0]!)).toMatchObject({ id: 4, n: 5, actualMhz: 100000, matricesTotal: before.matricesTotal });
    const after = board.snapshot();
    expect(after.ownerRole).toBe(ROLE_USB);
    expect(after.sid).toBe(9);
    expect(after.matricesTotal).toBe(before.matricesTotal);
    expect(after.sent).toBe(before.sent);
    // The diagnostic query did not renew lastPing: at exactly 2 s after START the session times out.
    // 诊断查询不续租：START 后整 2 s 仍超时。
    board.poll(2_001_000);
    expect(board.snapshot()).toMatchObject({ state: 'fault', fault: 2, ownerRole: null, sid: 0 });
    // PING does renew: start, ping at 1.5 s, still active at 3.4 s, timeout at exactly 3.5 s. / PING 续租。
    const pinged = makeL1V11Sim();
    startP2(pinged, 0, 1, 4, 1000);
    pinged.poll(1_499_999);
    dataFrames(pinged);
    const ping = ackOf(pinged, 0, buildPing(2, 9), 1_500_000);
    expect(ping.ack).toMatchObject({ original: 4, result: ACK_OK });
    pinged.poll(3_499_999);
    expect(pinged.snapshot().ownerRole).toBe(ROLE_USB);
    pinged.poll(3_500_000);
    expect(pinged.snapshot()).toMatchObject({ state: 'fault', fault: 2, ownerRole: null });
  });

  it('injected group drop advances seq, discards one output slot (+144 invalid points) and keeps +N matrices', () => {
    const board = makeL1V11Sim();
    startP2(board, 0, 1, 4, 1000);
    board.poll(10920);
    expect(dataFrames(board)).toHaveLength(1);
    board.dropNextFrames(1);
    board.poll(20920);
    expect(dataFrames(board)).toHaveLength(0);
    expect(board.snapshot()).toMatchObject({ matricesTotal: 10, acquired: 2, sent: 1, dropped: 1, invalidFrame: 1, discardedGroups: 1, invalidPoints: 144 });
    board.poll(30920);
    const next = dataFrames(board);
    expect(next).toHaveLength(1);
    expect(next[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 2, us: 21000 });
    expect(board.snapshot()).toMatchObject({ matricesTotal: 15, acquired: 3, sent: 2, discardedGroups: 1, invalidPoints: 144 });
    const ps = parseProfileStatus(xchg(board, 0, buildGetProfileStatus(52), 30920).frames[0]!);
    expect(ps).toMatchObject({ id: 4, n: 5, actualMhz: 100000, matricesTotal: 15, discardedGroups: 1, invalidPoints: 144, maxConvertUs: 37 });
  });

  it('max_convert_us keeps the cumulative maximum across profile sessions', () => {
    const board = makeL1V11Sim();
    ackOf(board, 0, buildStartProfile(1, 123, 1, 1, 10000), 1000);
    board.poll(1000 + 63920);
    expect(dataFrames(board)).toHaveLength(1);
    expect(board.snapshot()).toMatchObject({ matricesTotal: 32, maxConvertUs: 172 });
    ackOf(board, 0, buildStop(2, 9), 100000);
    ackOf(board, 0, buildStartProfile(3, 123, 1, 4, 100000), 200000);
    board.poll(200000 + 9920);
    expect(dataFrames(board)).toHaveLength(1);
    const ps = parseProfileStatus(xchg(board, 0, buildGetProfileStatus(4), 210000).frames[0]!);
    expect(ps).toMatchObject({ id: 4, n: 5, matricesTotal: 37, maxConvertUs: 172 });
  });
});

describe('dual-port arbitration and shared identity', () => {
  it('USB1/USB2 share UID/boot/version/identity but expose role-specific tables and owner arbitration', () => {
    const board = makeL1V11Sim();
    const usbInfo = infoOf(board, 0, 1, 100);
    const uartInfo = infoOf(board, 1, 1, 100);
    expect(usbInfo.uid).toEqual(uartInfo.uid);
    expect(usbInfo.boot).toBe(uartInfo.boot);
    expect(usbInfo.firmwareVersion).toBe(uartInfo.firmwareVersion);
    expect(usbInfo.identity).toEqual(uartInfo.identity);
    expect(usbInfo.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(uartInfo.profileTable!.entries.map((e) => e.id)).toEqual([1]);
    // USB1 starts id4 seq2 (sid 9). / USB1 启动档 4。
    const usbStart = ackOf(board, 0, buildStartProfile(2, 123, 1, 4, 100000), 1000);
    expect(usbStart.ack).toMatchObject({ original: T_START_PROFILE, result: ACK_OK, mhz: 100000 });
    expect(usbStart.frame.sid).toBe(9);
    // USB2 cannot steal: START_PROFILE -> BUSY, PING/STOP -> BAD_SESSION without touching session. / 另一口不干扰。
    expect(ackOf(board, 1, buildStartProfile(2, 123, 1, 1, 10000), 2000).ack.result).toBe(ACK_BUSY);
    expect(ackOf(board, 1, buildPing(3, 9), 2000).ack.result).toBe(ACK_BAD_SESSION);
    expect(ackOf(board, 1, buildStop(4, 9), 2000).ack.result).toBe(ACK_BAD_SESSION);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', ownerRole: ROLE_USB, sid: 9, profileId: 4 });
    // USB2 may query 0x89: header sid = current owner sid, profile fields visible. / 非 owner 口可查 0x89。
    const fromUart = xchg(board, 1, buildGetProfileStatus(5), 2000);
    expect(fromUart.frames[0]!.sid).toBe(9);
    expect(parseProfileStatus(fromUart.frames[0]!)).toMatchObject({ id: 4, n: 5, actualMhz: 100000 });
    // Owner PING works; USB1 STOP succeeds. / owner 可 PING/STOP。
    expect(ackOf(board, 0, buildPing(3, 9), 2000).ack.result).toBe(ACK_OK);
    expect(ackOf(board, 0, buildStop(4, 9), 2000).ack.result).toBe(ACK_OK);
    // Now UART owns id1 at 10 Hz (sid 10). / 切到 UART 档 1。
    const uartStart = ackOf(board, 1, buildStartProfile(6, 123, 1, 1, 10000), 3000);
    expect(uartStart.ack).toMatchObject({ result: ACK_OK, mhz: 10000 });
    expect(uartStart.frame.sid).toBe(10);
    expect(board.snapshot()).toMatchObject({ ownerRole: ROLE_UART, sid: 10, profileId: 1, profileN: 32, mode: MODE_P2 });
    expect(ackOf(board, 0, buildStartProfile(5, 123, 1, 4, 100000), 4000).ack.result).toBe(ACK_BUSY);
    // UART frame timing: first group after 63.92 ms span, period 100 ms. / UART 10Hz×32 时序。
    board.poll(3000 + 63919);
    expect(dataFrames(board, 1)).toHaveLength(0);
    board.poll(3000 + 63920);
    const uartData = dataFrames(board, 1);
    expect(uartData).toHaveLength(1);
    expect(uartData[0]).toMatchObject({ kind: T_DATA, sid: 10, seq: 0, us: 3000 });
    expect(board.snapshot()).toMatchObject({ matricesTotal: 32, acquired: 1, sent: 1 });
    expect(ackOf(board, 1, buildStop(7, 10), 70000).ack.result).toBe(ACK_OK);
    expect(board.snapshot()).toMatchObject({ state: 'idle', ownerRole: null, sid: 0 });
  });
});

describe('heartbeat timeout, link loss and wrong-owner STOP', () => {
  it('heartbeat timeout at exactly 2 s: STATUS vector-exact, state FAULT(3)/fault TIMEOUT(2)', () => {
    const board = makeL1V11Sim();
    startP2(board, 0, 1, 4, 1000);
    // Pre-poll at 2,000,999 is still inside the 2 s window; 2,001,000 is exactly the boundary. / 边界 2 s。
    board.poll(2_000_999);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', ownerRole: ROLE_USB });
    dataFrames(board);
    board.poll(2_001_000);
    dataFrames(board);
    expect(board.snapshot()).toMatchObject({ state: 'fault', fault: 2, ownerRole: null, sid: 0, profileId: 0, lastStopReason: 'heartbeat_timeout' });
    const status = xchg(board, 0, buildGetStatus(2), 2_001_000);
    expect(status.frames[0]!.sid).toBe(0);
    expect(parseStatus(status.frames[0]!)).toMatchObject({ state: 3, owner: 0, mode: 0, fault: 2, actualMhz: 0 });
    // Fresh board: the vector's GET_STATUS at the boundary is byte-exact. / 向量逐字节对拍。
    const direct = makeL1V11Sim();
    startP2(direct, 0, 1, 4, 1000);
    const rawStatus = xchg(direct, 0, buildGetStatus(2), 2_001_000);
    expect(bytesToHex(rawStatus.raw)).toBe(V.statusTimeout);
    // A new-seq START_PROFILE after timeout succeeds with sid 10 and clears fault (vector-exact). / 超时后新 seq 重启。
    const restarted = makeL1V11Sim();
    startP2(restarted, 0, 1, 4, 1000);
    const restart = ackOf(restarted, 0, buildStartProfile(2, 123, 1, 4, 100000), 2_002_000);
    expect(restart.rawHex).toBe(V.ackRestartTimeout);
    expect(restart.frame.sid).toBe(10);
    expect(restarted.snapshot()).toMatchObject({ state: 'continuous', fault: 0, sid: 10, profileId: 4 });
  });

  it('link loss faults owner with LINK(3), clears caches, and a new seq restarts after link up (vectors)', () => {
    const board = makeL1V11Sim();
    startP2(board, 0, 1, 4, 1000);
    board.linkDown(1, 1500);
    expect(board.snapshot()).toMatchObject({ state: 'fault', fault: 3, ownerRole: null, sid: 0, profileId: 0, lastStopReason: 'link_loss' });
    // LINK down for USB1 leaves USB2 diagnostics available; STATUS vector-exact. / 另一口诊断仍可用。
    const status = xchg(board, 1, buildGetStatus(2), 1600);
    expect(bytesToHex(status.raw)).toBe(V.statusLink);
    expect(parseStatus(status.frames[0]!)).toMatchObject({ state: 3, owner: 0, mode: 0, fault: 3, actualMhz: 0 });
    const ps = xchg(board, 1, buildGetProfileStatus(3), 1600);
    expect(ps.frames[0]!.sid).toBe(0);
    expect(parseProfileStatus(ps.frames[0]!)).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
    board.linkUp(1, 1600);
    const restart = ackOf(board, 0, buildStartProfile(2, 123, 1, 4, 100000), 2000);
    expect(restart.rawHex).toBe(V.ackRestartLink);
    expect(restart.frame.sid).toBe(10);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', fault: 0, sid: 10, profileId: 4 });
    // Down ports ignore traffic until linkUp. / 断链端口忽略输入。
    const down = makeL1V11Sim();
    down.linkDown(1, 100);
    expect(xchg(down, 0, buildGetInfo(1), 200).raw).toHaveLength(0);
    down.linkUp(1, 300);
    expect(xchg(down, 0, buildGetInfo(1), 400).frames).toHaveLength(1);
  });

  it('wrong-owner STOP returns BAD_SESSION with header sid and never disturbs the session (vector-exact)', () => {
    const board = makeL1V11Sim();
    startP2(board, 0, 1, 4, 1000);
    const stop = ackOf(board, 1, buildStop(2, 9), 2000);
    expect(stop.rawHex).toBe(V.ackStopWrongOwner);
    expect(stop.ack).toMatchObject({ original: 3, result: ACK_BAD_SESSION });
    expect(stop.frame.sid).toBe(9);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', ownerRole: ROLE_USB, sid: 9, profileId: 4, stops: 0 });
    // Owner PING still OK, owner STOP still OK. / 原会话不受影响。
    expect(ackOf(board, 0, buildPing(3, 9), 2100).ack.result).toBe(ACK_OK);
    expect(ackOf(board, 0, buildStop(4, 9), 2200).ack.result).toBe(ACK_OK);
  });
});


describe('high-rate catch-up and backlog accounting (poll emits every due frame)', () => {
  it('U 1876 mHz: one 5 ms poll emits all 9 due groups in order with per-group t_us and seq', () => {
    const board = makeL1V11Sim({ experimental: true });
    ackOf(board, 0, buildStartProfile(1, 123, 1, 9, 1876172), 1000);
    board.poll(6000);
    const frames = dataFrames(board);
    expect(frames).toHaveLength(9);
    expect(frames.map((f) => f.seq)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8]);
    expect(frames.map((f) => f.us)).toEqual([1000, 1533, 2066, 2599, 3132, 3665, 4198, 4731, 5264]);
    expect(frames.every((f) => f.kind === T_DATA && f.sid === 9 && f.payload.length === 288)).toBe(true);
    expect(board.snapshot()).toMatchObject({ catchUpFrames: 9, backlogDropped: 0, backlogEvents: 0, peakPollFrames: 9, matricesTotal: 9, acquired: 9, sent: 9, maxConvertUs: 12 });
  });

  it('per-poll cap drops whole overdue groups, advances seq/counters and re-anchors without mixing', () => {
    const board = makeL1V11Sim({ experimental: true, maxCatchUpFrames: 4 });
    ackOf(board, 0, buildStartProfile(1, 123, 1, 9, 1876172), 1000);
    board.poll(6000);
    let frames = dataFrames(board);
    expect(frames.map((f) => f.seq)).toEqual([0, 1, 2, 3]);
    expect(frames.map((f) => f.us)).toEqual([1000, 1533, 2066, 2599]);
    // 9 groups were due; 4 emitted, 5 whole groups skipped (seq 4..8 discarded, one slot each).
    // 到期 9 组：发 4 组，整组跳过 5 组（seq 4..8 各记 1 个废弃槽）。
    expect(board.snapshot()).toMatchObject({
      catchUpFrames: 4, peakPollFrames: 4, backlogDropped: 5, backlogEvents: 1,
      acquired: 9, sent: 4, dropped: 5, invalidFrame: 5, discardedGroups: 5, invalidPoints: 720, matricesTotal: 9
    });
    // Next due group is group start 5797 us (due 6289 us): seq 9, no mixed group. / 时间轴重锚且不混组。
    board.poll(6289);
    frames = dataFrames(board);
    expect(frames).toHaveLength(1);
    expect(frames[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 9, us: 5797 });
    expect(board.snapshot()).toMatchObject({ acquired: 10, sent: 5, matricesTotal: 10, backlogDropped: 5, backlogEvents: 1 });
    // 0x89 exposes the skipped groups and invalid points (per-group slot, not multiplied by N). / 0x89 暴露积压计数。
    const ps = parseProfileStatus(xchg(board, 0, buildGetProfileStatus(2), 6289).frames[0]!);
    expect(ps).toMatchObject({ id: 9, n: 1, matricesTotal: 10, discardedGroups: 5, invalidPoints: 720, maxConvertUs: 12 });
  });

  it('legacy START continuous path also emits all due frames and accounts backlog slots', () => {
    const board = makeL1V11Sim({ maxCatchUpFrames: 4 });
    ackOf(board, 0, buildStart(1, 123, MODE_P2, false, 1, 500000), 1000);
    board.poll(11000);
    const frames = dataFrames(board);
    expect(frames).toHaveLength(4);
    expect(frames.map((f) => f.seq)).toEqual([0, 1, 2, 3]);
    expect(frames.map((f) => f.us)).toEqual([3000, 5000, 7000, 9000]);
    expect(board.snapshot()).toMatchObject({ catchUpFrames: 4, peakPollFrames: 4, backlogDropped: 1, backlogEvents: 1, acquired: 5, sent: 4, dropped: 1, invalidFrame: 1, discardedGroups: 1, invalidPoints: 144, matricesTotal: 0 });
    board.poll(13000);
    const next = dataFrames(board);
    expect(next).toHaveLength(1);
    expect(next[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 5, us: 13000 });
    // 2 ms polling never triggers backlog for 1876 mHz U streams: 1 s -> 1876 output frames. / 1 秒 1876 帧。
    const fast = makeL1V11Sim({ experimental: true });
    ackOf(fast, 0, buildStartProfile(1, 123, 1, 9, 1876172), 1000);
    let total = 0;
    let maxBurst = 0;
    for (let now = 3000; now <= 1_001_000; now += 2000) {
      fast.poll(now);
      const due = dataFrames(fast);
      total += due.length;
      if (due.length > maxBurst) maxBurst = due.length;
    }
    expect(total).toBe(1876);
    expect(maxBurst).toBeLessThanOrEqual(4);
    expect(fast.snapshot()).toMatchObject({ acquired: 1876, sent: 1876, matricesTotal: 1876, backlogDropped: 0, backlogEvents: 0, peakPollFrames: maxBurst });
    expect(fast.snapshot().catchUpFrames).toBeGreaterThan(1800);
  });
});

describe('legacy 1.0.2 board and unchanged default simulators', () => {
  it('INFO matches legacy 1.0.2 vectors: no 0x22/0x23, old tag3/caps, gate=legacy', () => {
    const board = makeL1Legacy102Sim();
    expect(xchgHex(board, 0, buildGetInfo(1), 0)).toBe(V.legInfoUsb);
    expect(xchgHex(board, 1, buildGetInfo(1), 0)).toBe(V.legInfoUart);
    const usb = infoOf(board, 0, 1, 100);
    expect(usb).toMatchObject({ firmwareVersion: '1.0.2', hardwareVersion: 'V1-mini', role: 1, maxAcqMhz: 500000, maxPortMhz: 500000, caps: 7 });
    expect(usb.identityPresent).toBe(false);
    expect(usb.identity).toBeNull();
    expect(usb.profileTablePresent).toBe(false);
    expect(usb.profileTable).toBeNull();
    expect(usb.modeTable).toEqual([{ mode: 1, mhz: 500000 }, { mode: 2, mhz: 500000 }]);
    expect(identityGate(usb)).toMatchObject({ code: 'legacy', canStart: true, canUseProfiles: false, legacy: true });
    const uart = infoOf(board, 1, 1, 100);
    expect(uart).toMatchObject({ role: 2, maxAcqMhz: 500000, maxPortMhz: 10000, caps: 3 });
    expect(uart.modeTable).toEqual([{ mode: 1, mhz: 10000 }, { mode: 2, mhz: 10000 }]);
    expect(uart.identity).toBeNull();
    expect(uart.profileTable).toBeNull();
    expect(board.isReady()).toBe(true);
    expect(board.snapshot().identity).toBeNull();
  });

  it('ignores 0x08/0x09 (no new-command leakage) while legacy START works', () => {
    const board = makeL1Legacy102Sim();
    const newStart = xchg(board, 0, buildStartProfile(1, 123, 1, 4, 100000), 1000);
    expect(newStart.raw).toHaveLength(0);
    expect(newStart.frames).toHaveLength(0);
    const newQuery = xchg(board, 0, buildGetProfileStatus(2), 2000);
    expect(newQuery.raw).toHaveLength(0);
    expect(board.snapshot()).toMatchObject({ state: 'idle', sid: 0, starts: 0 });
    // Old START continuous P2 500 Hz on USB: sid 9, DATA t_us = emission time, period 2 ms.
    const ack = ackOf(board, 0, buildStart(3, 123, MODE_P2, false, 1, 500000), 3000);
    expect(ack.ack).toMatchObject({ original: 2, result: ACK_OK, mhz: 500000 });
    expect(ack.frame.sid).toBe(9);
    board.poll(4999);
    expect(dataFrames(board)).toHaveLength(0);
    board.poll(5000);
    const data = dataFrames(board);
    expect(data).toHaveLength(1);
    expect(data[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 0, us: 5000 });
    // B debug mode accepted on 1.0.2; UART 10 Hz accepted / 10001 rejected; single read works.
    expect(ackOf(makeL1Legacy102Sim(), 0, buildStart(1, 123, MODE_B, false, 1, 100000), 1000).ack.result).toBe(ACK_OK);
    expect(ackOf(makeL1Legacy102Sim(), 1, buildStart(1, 123, MODE_P2, false, 1, 10000), 1000).ack.result).toBe(ACK_OK);
    expect(ackOf(makeL1Legacy102Sim(), 1, buildStart(1, 123, MODE_P2, false, 1, 10001), 1000).ack.result).toBe(ACK_RATE_LIMIT);
    expect(ackOf(makeL1Legacy102Sim(), 0, buildStart(1, 123, MODE_P2, true, 1, 0), 1000).ack.result).toBe(ACK_OK);
    // Old boards still stop on heartbeat timeout into idle (legacy behaviour). / 旧板超时回 idle。
    const hb = makeL1Legacy102Sim();
    ackOf(hb, 0, buildStart(1, 123, MODE_P2, false, 1, 10000), 1000);
    hb.poll(2_001_000);
    expect(hb.snapshot()).toMatchObject({ state: 'idle', fault: 2, ownerRole: null, lastStopReason: 'heartbeat_timeout' });
  });

  it('keeps default makeL1Sim/makeSim32 behaviour unchanged', () => {
    const l1 = makeL1Sim();
    const info = infoOf(l1, 0, 1, 100);
    expect(info).toMatchObject({ firmwareVersion: '1.2.0', hardwareVersion: 'V1-mini', maxAcqMhz: 520833, maxPortMhz: 520833, caps: 7 });
    expect(info.identityPresent).toBe(false);
    expect(info.profileTablePresent).toBe(false);
    expect(info.modeTablePresent).toBe(false);
    expect(info.tlvs.some((t) => t.tag === 0x90)).toBe(true);
    expect(l1.uid).toEqual(uidFromText('L1-A'));
    expect(xchg(l1, 0, buildStartProfile(1, 123, 1, 4, 100000), 1000).raw).toHaveLength(0);
    expect(xchg(l1, 0, buildGetProfileStatus(2), 1000).raw).toHaveLength(0);
    // 123456 mHz legacy echo and 8100 us data interval stay unchanged. / 旧行为保持。
    const board = makeL1Sim();
    const ack = ackOf(board, 0, buildStart(1, 123, MODE_P2, false, 1, 123456), 1_000_000);
    expect(ack.ack).toMatchObject({ result: ACK_OK, mhz: 123456 });
    board.poll(1_008_100);
    const data = dataFrames(board);
    expect(data).toHaveLength(1);
    expect(data[0]).toMatchObject({ seq: 0, us: 1_008_100 });
    // 32x32 remains a bidirectional 0xFF01 planner board. / 32×32 规划板标识不变。
    const sim32 = makeSim32();
    const sInfo = infoOf(sim32, 0, 1, 100);
    expect(sInfo).toMatchObject({ model: 0xff01, rows: 32, cols: 32, mapId: 9, firmwareVersion: null });
    expect(sInfo.identity).toBeNull();
    expect(sInfo.profileTable).toBeNull();
  });
});

describe('legacy START 0x02 on V1.1 boards', () => {
  it('keeps continuous/single semantics and accepts B/P2 within caps/limits', () => {
    const board = makeL1V11Sim();
    const ack = ackOf(board, 0, buildStart(1, 123, MODE_P2, false, 1, 500000), 1000);
    expect(ack.ack).toMatchObject({ original: 2, result: ACK_OK, mhz: 500000 });
    expect(ack.frame.sid).toBe(9);
    board.poll(2999);
    expect(dataFrames(board)).toHaveLength(0);
    board.poll(3000);
    const data = dataFrames(board);
    expect(data).toHaveLength(1);
    expect(data[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 0, us: 3000 });
    // 0x89 on legacy path: id 0, N 1, actual mHz, header sid 9. / 旧路径 0x89。
    const ps = xchg(board, 0, buildGetProfileStatus(2), 3000);
    expect(ps.frames[0]!.sid).toBe(9);
    expect(parseProfileStatus(ps.frames[0]!)).toMatchObject({ id: 0, n: 1, actualMhz: 500000, matricesTotal: 0 });
    // single read: mHz=0 ACK, 0x89 N=1 mHz=0 while active, one DATA then idle. / 单次语义。
    const singleBoard = makeL1V11Sim();
    const sAck = ackOf(singleBoard, 0, buildStart(1, 123, MODE_P2, true, 1, 0), 1000);
    expect(sAck.ack).toMatchObject({ result: ACK_OK, mhz: 0 });
    const activePs = xchg(singleBoard, 0, buildGetProfileStatus(2), 1500);
    expect(activePs.frames[0]!.sid).toBe(9);
    expect(parseProfileStatus(activePs.frames[0]!)).toMatchObject({ id: 0, n: 1, actualMhz: 0 });
    singleBoard.poll(2000);
    const sd = dataFrames(singleBoard);
    expect(sd).toHaveLength(1);
    expect(sd[0]).toMatchObject({ kind: T_DATA, sid: 9, seq: 0, us: 2000 });
    expect(singleBoard.snapshot()).toMatchObject({ state: 'idle', sid: 0, lastStopReason: 'single_done' });
    expect(parseProfileStatus(xchg(singleBoard, 0, buildGetProfileStatus(3), 2000).frames[0]!)).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
    // B debug and P2 accepted via old START; F/U rejected (only 0x08). / 旧 START 不开放 F/U。
    expect(ackOf(makeL1V11Sim(), 0, buildStart(1, 123, MODE_B, false, 1, 100000), 1000).ack.result).toBe(ACK_OK);
    expect(ackOf(makeL1V11Sim(), 0, buildStart(1, 123, MODE_F, false, 1, 100000), 1000).ack.result).toBe(ACK_UNSUPPORTED);
    expect(ackOf(makeL1V11Sim(), 0, buildStart(1, 123, MODE_U, false, 1, 100000), 1000).ack.result).toBe(ACK_UNSUPPORTED);
    expect(ackOf(makeL1V11Sim(), 0, buildStart(1, 123, MODE_P2, true, 1, 10), 1000).ack.result).toBe(ACK_BAD_ARGUMENT);
    // USB legacy cap is 500000 even on experimental builds. / 实验构建旧 START 上限仍 500000。
    expect(ackOf(makeL1V11Sim(), 0, buildStart(1, 123, MODE_P2, false, 1, 500001), 1000).ack.result).toBe(ACK_RATE_LIMIT);
    expect(ackOf(makeL1V11Sim({ experimental: true }), 0, buildStart(1, 123, MODE_B, false, 1, 500000), 1000).ack.result).toBe(ACK_OK);
    expect(ackOf(makeL1V11Sim({ experimental: true }), 0, buildStart(1, 123, MODE_B, false, 1, 500001), 1000).ack.result).toBe(ACK_RATE_LIMIT);
    // UART legacy START 10 Hz accepted, 10001 rejected; single allowed. / UART 上限 10000。
    expect(ackOf(makeL1V11Sim(), 1, buildStart(1, 123, MODE_P2, false, 1, 10000), 1000).ack.result).toBe(ACK_OK);
    expect(ackOf(makeL1V11Sim(), 1, buildStart(1, 123, MODE_P2, false, 1, 10001), 1000).ack.result).toBe(ACK_RATE_LIMIT);
    expect(ackOf(makeL1V11Sim(), 1, buildStart(1, 123, MODE_P2, true, 1, 0), 1000).ack.result).toBe(ACK_OK);
    // Legacy path echoes the requested mHz (unchanged old simulator behaviour). / 旧路径回显请求 mHz。
    expect(ackOf(makeL1V11Sim(), 0, buildStart(1, 123, MODE_P2, false, 1, 123456), 1000).ack.mhz).toBe(123456);
    // Legacy START is blocked on an empty/down-rated table only by the effective ceiling. / 降额空表旧能力仍可用。
    const deratedEmpty = makeL1V11Sim({ uartMaxMhz: 5000 });
    expect(ackOf(deratedEmpty, 1, buildStart(1, 123, MODE_P2, false, 1, 10000), 1000).ack.result).toBe(ACK_RATE_LIMIT);
    expect(ackOf(deratedEmpty, 1, buildStart(2, 123, MODE_P2, false, 1, 5000), 1000).ack.result).toBe(ACK_OK);
    expect(infoOf(deratedEmpty, 1, 3, 1000).profileTable).toMatchObject({ count: 0, entries: [] });
  });

  it('refuses START on unverified/conflict identities while diagnostics/STOP remain available', () => {
    const identities = [makeL1V11Sim({ observed: 0 }), makeL1V11Sim({ observed: 1, flashKiB: 128 })];
    for (const board of identities) {
      const old = ackOf(board, 0, buildStart(1, 123, MODE_P2, false, 1, 10000), 1000);
      expect(old.ack.result).toBe(ACK_NOT_READY);
      expect(old.frame.sid).toBe(0);
      expect(board.snapshot()).toMatchObject({ state: 'idle', sid: 0, starts: 0, fault: 0 });
      const ps = parseProfileStatus(xchg(board, 0, buildGetProfileStatus(2), 2000).frames[0]!);
      expect(ps).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
      const st = xchg(board, 0, buildGetStatus(3), 2000);
      expect(parseStatus(st.frames[0]!)).toMatchObject({ state: 0, owner: 0, fault: 0 });
      expect(ackOf(board, 0, buildStop(4, 0), 2000).ack.result).toBe(ACK_BAD_SESSION);
      expect(infoOf(board, 0, 5, 2000).identityPresent).toBe(true);
    }
  });
});

describe('SimBoard V1.1 reset/reboot and 32x32 isolation', () => {
  it('reset clears session/profile counters and boot id invalidates old requests', () => {
    const board = makeL1V11Sim();
    startP2(board, 0, 1, 4, 1000);
    board.poll(10920);
    expect(dataFrames(board)).toHaveLength(1);
    expect(board.snapshot()).toMatchObject({ matricesTotal: 5, sent: 1, profileId: 4 });
    board.reset(456);
    expect(board.snapshot()).toMatchObject({
      state: 'idle', ownerRole: null, sid: 0, mode: 0, mhz: 0, acquired: 0, sent: 0, dropped: 0,
      fault: 0, profileId: 0, profileN: 0, matricesTotal: 0, discardedGroups: 0, invalidPoints: 0,
      txHighWater: 0, maxConvertUs: 0, catchUpFrames: 0, backlogDropped: 0, backlogEvents: 0, peakPollFrames: 0,
      lastStopReason: ''
    });
    const info = infoOf(board, 0, 1, 500);
    expect(info.boot).toBe(456);
    expect(info.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(info.identity!.target).toBe(TARGET_H743);
    expect(ackOf(board, 0, buildStartProfile(2, 123, 1, 4, 100000), 600).ack.result).toBe(ACK_BAD_SESSION);
    const ok = ackOf(board, 0, buildStartProfile(3, 456, 1, 4, 100000), 700);
    expect(ok.ack.result).toBe(ACK_OK);
    expect(ok.frame.sid).toBeGreaterThan(0);
  });
});
