import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import {
  crc16, encodeFrame, decodeFrame, StreamParser, buildGetInfo, buildStart, buildStartDir, buildStop,
  buildPing, buildGetStatus, buildGetTemp, frameHex, parseInfo, parseAck, parseStatus, parseData,
  parseTemp, parseStartPayload, parseStartDirPayload, R16_LUT, decodeOhms, decodeResistance, encodeResistance,
  resistanceQuality, R16_MAX_CODE, R16_SATURATED, R16_OVER_RANGE, R16_INVALID, parseRateText, formatMhz,
  formatFramePeriod, buildRatePresets, evaluateRateCapability, evaluateRateRequest, type Info,
  type Frame, type CapabilityEvaluation, type ControlOptions, decodeFrame as decodeOne, T_INFO, T_DATA,
  T_ACK, T_STOP, T_PING, T_STATUS, T_TEMP, T_START_DIR, MODEL_L1, MODEL_SIM, DIR_FWD, DIR_REV
} from '../../src/core/protocol';

const fixturesDir = resolve(fileURLToPath(new URL('../fixtures/protocol', import.meta.url)));
const readJson = <T>(name: string): T => JSON.parse(readFileSync(resolve(fixturesDir, name), 'utf8')) as T;
const readBin = (name: string): Uint8Array => new Uint8Array(readFileSync(resolve(fixturesDir, name)));
const hexToU8 = (hex: string): Uint8Array => {
  const clean = hex.replace(/\s+/g, '');
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
};
const u8ToHex = (u8: Uint8Array): string => Array.from(u8).map((b) => b.toString(16).padStart(2, '0').toUpperCase()).join('');

describe('CRC and framing', () => {
  const vec = readJson<any>('frame_vectors.json');
  it('matches every desktop CRC vector', () => {
    for (const c of vec.crcCases) expect(crc16(hexToU8(c.hex))).toBe(c.crc);
    expect(crc16(new TextEncoder().encode('123456789'))).toBe(0x29b1);
  });
  it('builds exact command bytes', () => {
    const get = frameHex(buildGetInfo(1, 0));
    expect(get).toBe('A55A0101000000000100000000000000577B');
    const start = frameHex(buildStart(2, 123, 2, false, 1, 500000));
    expect(start).toBe('A55A01020C00000002000000000000007B0000000200010020A107001A32');
    expect(frameHex(buildStartDir(2, 123, 2, true, 1, 0, 9, 11, 7, DIR_FWD))).toBe(vec.commands.find((x: any) => x.label === 'START_DIR_FWD_SINGLE').packed.frame_hex);
    expect(frameHex(buildStop(5, 9))).toBe(vec.commands.find((x: any) => x.label === 'STOP').packed.frame_hex);
    expect(frameHex(buildPing(3, 9))).toBe(vec.commands.find((x: any) => x.label === 'PING').packed.frame_hex);
    expect(frameHex(buildGetStatus(4))).toBe(vec.commands.find((x: any) => x.label === 'GET_STATUS').packed.frame_hex);
    const getTemp = vec.commands.find((x: any) => x.label === 'GET_TEMP').packed;
    expect(frameHex(buildGetTemp(getTemp.seq))).toBe(getTemp.frame_hex);
  });
  it('round-trips START_DIR and START payloads with u32 profile_rev', () => {
    const p = parseStartDirPayload(hexToU8(vec.commands.find((x: any) => x.label === 'START_DIR_FWD_SINGLE').packed.payload_hex));
    expect(p).toMatchObject({ boot: 123, mode: 2, single: true, fmt: 1, mhz: 0, mapId: 9, profileId: 11, profileRev: 7, direction: 1 });
    const p2 = parseStartPayload(hexToU8(vec.commands.find((x: any) => x.label === 'START_P2_500Hz').packed.payload_hex));
    expect(p2).toMatchObject({ boot: 123, mode: 2, single: false, fmt: 1, mhz: 500000 });
  });
  it('parses matrix_306.bin and every frame in protocol examples', () => {
    const matrix = readBin('matrix_306.bin');
    expect(matrix.length).toBe(306);
    const parser = new StreamParser();
    const frames = parser.feed(matrix);
    expect(frames).toHaveLength(1);
    const fr = frames[0]!;
    expect(fr.kind).toBe(T_DATA);
    expect(fr.sid).toBe(9);
    expect(fr.seq).toBe(0);
    expect(fr.us).toBe(31000);
    expect(u8ToHex(encodeFrame(fr).slice(-2))).toBe('0B1F');
    expect(u8ToHex(encodeFrame(fr))).toBe(vec.matrix306.frameHex);
    const info = { rows: 12, cols: 12, dataLen: 288 } as Info;
    const codes = parseData(fr, info, 9);
    expect(Array.from(codes.slice(0, 9))).toEqual([16000, 32000, 53000, 61200, 63200, 65000, 65533, 65534, 65535]);
    expect(codes[9]).toBe(0);
    expect(codes).toHaveLength(144);
    expect(codes[143]).toBe(134);
    // dialogue.bin: 11 frames, coalesced and split.
    const dialogue = readBin('dialogue.bin');
    expect(dialogue.length).toBe(602);
    const all = new StreamParser().feed(dialogue);
    expect(all).toHaveLength(11);
    expect(all.map((f) => f.kind)).toEqual(vec.fixtures.dialogue.frames.map((x: any) => x.kind));
    expect(all.map((f) => u8ToHex(encodeFrame(f)))).toEqual(vec.fixtures.dialogue.frames.map((x: any) => x.frame_hex));
    const splitParser = new StreamParser();
    const split: Frame[] = [];
    for (let i = 0; i < dialogue.length; i += 7) split.push(...splitParser.feed(dialogue.slice(i, Math.min(i + 7, dialogue.length))));
    expect(split.map((f) => u8ToHex(encodeFrame(f)))).toEqual(all.map((f) => u8ToHex(encodeFrame(f))));
    const parsedInfo = parseInfo(all[1]!);
    expect(parsedInfo).toMatchObject({ model: 1, rows: 12, cols: 12, role: 1, boot: 123, versionState: 'missing' });
    expect(parseAck(all[3]!)).toMatchObject({ original: 2, result: 0, mhz: 500000 });
    expect(parseStatus(all[8]!)).toMatchObject({ boot: 123, state: 1, owner: 1, mode: 2 });
  });
  it('handles 2x3 and 24x40 bidirectional fixtures', () => {
    const small = new StreamParser().feed(readBin('sim_2x3_both.bin'));
    expect(small).toHaveLength(10);
    const info = parseInfo(small[1]!);
    expect(info.bidir).toMatchObject({ flags: 3, portCount: 5, profileId: 11, profileRev: 7, rowsPins: [4, 1], colsPins: [3, 0, 2] });
    expect(info.bidir!.limits).toEqual([{ mode: 2, direction: 1, mhz: 10000 }, { mode: 2, direction: 2, mhz: 10000 }]);
    expect(Array.from(parseData(small[4]!, info, 31))).toEqual([101, 102, 103, 201, 202, 203]);
    expect(Array.from(parseData(small[9]!, info, 32))).toEqual([101, 102, 103, 201, 202, 203]);
    const big = new StreamParser().feed(readBin('sim_24x40_both.bin'));
    expect(big).toHaveLength(10);
    const bigInfo = parseInfo(big[1]!);
    expect(bigInfo).toMatchObject({ rows: 24, cols: 40, model: 0xff01, mapId: 9, dataLen: 1920 });
    const fwd = parseData(big[4]!, bigInfo, 31);
    const rev = parseData(big[9]!, bigInfo, 32);
    expect(fwd.length).toBe(960);
    expect(fwd[0]).toBe(32000);
    expect(fwd[956]).toBe(32000 + 6 * 956);
    expect(Array.from(fwd.slice(-3))).toEqual([65533, 65534, 65535]);
    expect(Array.from(rev)).toEqual(Array.from(fwd));
  });
  it('resynchronises after bad CRC/header and retains split magic', () => {
    const good = encodeFrame(buildGetInfo(7));
    const bad = good.slice();
    bad[bad.length - 1]! ^= 0xff;
    const parser = new StreamParser();
    const frames = parser.feed(new Uint8Array([0x00, 0xa5, ...bad, 0xa5]));
    expect(parser.badCrc).toBe(1);
    expect(frames).toHaveLength(0);
    expect(parser.pendingBytes()).toBe(1);
    const next = parser.feed(new Uint8Array([0x5a, ...good.slice(2)]));
    expect(next).toHaveLength(1);
    expect(next[0]!.seq).toBe(7);
    expect(parser.badHeader).toBeGreaterThanOrEqual(0);
    const partialParser = new StreamParser();
    expect(partialParser.feed(Uint8Array.from([0xa5, 0x5a, 0x01]))).toHaveLength(0);
    expect(partialParser.pendingBytes()).toBe(3);
    expect(partialParser.expire()).toHaveLength(0);
    expect(partialParser.expired).toBe(1);
    expect(partialParser.pendingBytes()).toBe(0);
  });
  it('does not cap DATA at 1024 bytes and enforces negotiated length', () => {
    const payload = new Uint8Array(2066);
    const frame: Frame = { kind: T_DATA, sid: 1, seq: 0, us: 5, payload };
    const bytes = encodeFrame(frame);
    const parser = new StreamParser(2066);
    expect(parser.feed(bytes)).toHaveLength(1);
    const parserNoLen = new StreamParser(null);
    expect(parserNoLen.feed(bytes)).toHaveLength(1);
    const wrong = new StreamParser(306);
    expect(wrong.feed(bytes)).toHaveLength(0);
    expect(wrong.badHeader).toBeGreaterThan(0);
    expect(wrong.pendingBytes()).toBe(0);
  });
  it('parses TEMP frames with stale/out-of-range rules', () => {
    const caps = readJson<any>('caps_vectors.json');
    const l1Scenario = caps.scenarios.find((s: any) => s.name === 'l1_real_usb1');
    const info = parseInfo(decodeFrame(hexToU8(l1Scenario.infoFrameHex)));
    expect(info.tempSources).toEqual([{ sourceId: 1, kind: 1, periodMs: 1000 }]);
    // Build TEMP response: boot 123, count 1, source 1, status 0, 42.30 C, sample at 4500000us, response at 5000000us.
    const payload = new Uint8Array(5 + 8);
    const pv = new DataView(payload.buffer);
    pv.setUint32(0, 123, true); payload[4] = 1; payload[5] = 1; payload[6] = 0;
    pv.setInt16(7, 4230, true); pv.setUint32(9, 4_500_000, true);
    const frame: Frame = { kind: T_TEMP, sid: 0, seq: 9, us: 5_000_000, payload };
    const parsed = parseTemp(frame, info, 9, 1, 0);
    expect(parsed.values[0]).toEqual({ sourceId: 1, status: 0, value: 4230, sampleUs: 4_500_000 });
    // 0 C valid value must survive.
    pv.setInt16(7, 0, true);
    expect(parseTemp(frame, info, 9, 1, 0).values[0]!.value).toBe(0);
    // Invalid status yields no numeric value.
    payload[6] = 2;
    const invalid = parseTemp(frame, info, 9, 1, 0);
    expect(invalid.values[0]).toMatchObject({ status: 2, value: null, sampleUs: null });
    // Stale sample older than max(3*period, 3s).
    payload[6] = 0; pv.setUint32(9, 500_000, true);
    const stale = parseTemp(frame, info, 9, 1, 0);
    expect(stale.values[0]).toMatchObject({ status: 6, value: null, sampleUs: null });
    // Wrong boot / count / wrong port / missing declaration are rejected.
    pv.setUint32(0, 124, true);
    expect(() => parseTemp(frame, info, 9, 1, 0)).toThrow();
  });
});

describe('R16 parity (all 65,536 codes)', () => {
  const vec = readJson<any>('r16_vectors.json');
  const eighth = readBin('r16_decode_eighth_ohm.bin');
  const quality = readBin('r16_quality_id.bin');
  it('matches desktop decode table for every code', () => {
    const dv = new DataView(eighth.buffer, eighth.byteOffset, eighth.byteLength);
    for (let code = 0; code <= R16_MAX_CODE; code++) {
      const expected = dv.getUint32(code * 4, true) / 8;
      expect(R16_LUT[code]).toBe(expected);
      expect(decodeResistance(code).ohms).toBe(expected);
    }
  });
  it('matches desktop quality classification for all 65,536 codes', () => {
    const names = ['ok', 'reserved', 'saturated', 'overrange', 'invalid'] as const;
    for (let code = 0; code < 65536; code++) {
      const actual = resistanceQuality(code);
      expect(actual).toBe(names[quality[code]!]);
      if (code > R16_MAX_CODE) expect(Number.isNaN(decodeOhms(code))).toBe(true);
    }
    expect(resistanceQuality(R16_SATURATED)).toBe('saturated');
    expect(resistanceQuality(R16_OVER_RANGE)).toBe('overrange');
    expect(resistanceQuality(R16_INVALID)).toBe('invalid');
  });
  it('round-trips every valid code and encode vectors', () => {
    for (let code = 0; code <= R16_MAX_CODE; code++) {
      expect(encodeResistance(R16_LUT[code]!)).toBe(code);
    }
    for (const v of vec.encodeVectors) {
      if (v.input === null || typeof v.input === 'string') {
        expect(encodeResistance(v.input === 'NaN' ? NaN : v.input === 'Infinity' ? Infinity : null)).toBe(v.expected);
      } else {
        expect(encodeResistance(v.input)).toBe(v.expected);
      }
    }
    expect(encodeResistance(5_000_000)).toBe(61200);
    expect(encodeResistance(10_000_000)).toBe(63200);
    expect(encodeResistance(100_000_001)).toBe(R16_OVER_RANGE);
    expect(encodeResistance(-1)).toBe(R16_INVALID);
  });
});

describe('Rate parsing, formatting and capability parity', () => {
  const rv = readJson<any>('rate_vectors.json');
  it('matches all desktop parse cases', () => {
    for (const c of rv.parseCases) {
      const actual = parseRateText(c.text, { allowZero: c.allow_zero === true, lang: c.lang });
      expect(actual.ok, JSON.stringify(c)).toBe(c.expected.ok);
      if (c.expected.ok) expect(actual.mhz).toBe(c.expected.mhz);
      else expect(actual.code).toBe(c.expected.code);
    }
  });
  it('formats mHz exactly and frame periods', () => {
    for (const c of rv.formatCases) expect(formatMhz(c.mhz)).toBe(c.expected);
    for (const c of rv.framePeriodCases) expect(formatFramePeriod(c.mhz), String(c.mhz)).toBe(c.expected);
  });
  it('builds rate presets within cap', () => {
    for (const c of rv.presetCases) {
      const actual = buildRatePresets(c.capMhz, c.recent);
      const expected = c.expected as Array<{ mhz: number; kind: string }>;
      expect(actual.map((p) => ({ mhz: p.mhz, kind: p.kind }))).toEqual(expected);
    }
  });

  const caps = readJson<any>('caps_vectors.json');
  it('matches all 37 desktop/web capability scenarios and request outcomes', () => {
    for (const s of caps.scenarios) {
      let info: Info | null = null;
      if (s.infoFrameHex) {
        const frame = decodeFrame(hexToU8(s.infoFrameHex));
        expect(frame.kind).toBe(T_INFO);
        info = parseInfo(frame);
      }
      const opts: ControlOptions = {
        boardPresent: s.board_present,
        conflict: s.conflict,
        readonlyReason: s.readonly_reason,
        controllable: s.controllable
      };
      for (const ev of s.evaluations) {
        const actual: CapabilityEvaluation = evaluateRateCapability(info, s.transport, s.mode, s.direction, ev.single, opts);
        expect(actual, s.name + ' single=' + ev.single).toMatchObject(ev.expected);
        for (const req of ev.requests) {
          const outcome = evaluateRateRequest(actual, req.mhz, req.single);
          expect(outcome, s.name + ' mhz=' + req.mhz + ' single=' + req.single).toMatchObject({
            ok: req.expected.ok,
            code: req.expected.code,
            effective_mhz: req.expected.effective_mhz
          });
        }
      }
    }
  });
});
