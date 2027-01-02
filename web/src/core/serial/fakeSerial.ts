import type { SerialPortLike } from '../transport/serialTransport';
import { SimBoard, makeL1Legacy102Sim, makeL1Sim, makeL1V11Sim, makeSim32, uidFromText } from '../sim/simBoard';

export interface FakeSerialBoardSnapshot {
  mode: string;
  uidHex: string;
  role: number;
  opened: boolean;
  connected: boolean;
  sent: number;
  acquired: number;
  startCount: number;
  stopCount: number;
  state: string;
  sid: number;
  boot: number;
  hwRevision: string | null;
  appVersion: string | null;
  /** V1.1 session/diagnostic fields (0/null on legacy boards). / V1.1 档会话与身份字段。 */
  profileId: number;
  profileN: number;
  tableVersion: number;
  target: number | null;
  observed: number | null;
  identityStatus: number | null;
  layoutId: number | null;
  firmwareVersion: string | null;
}

/**
 * Serial stand-in for automated tests: wraps a real SimBoard behind Web Serial-like streams.
 * The fake port can be closed and re-opened (needed for control switching / reconnect) and can simulate an unplug.
 * 串口替身：用真实 SimBoard 字节协议模拟 SerialPort；仅由测试钩子启用，不访问真实端口。
 */
export class FakeSerialPort implements SerialPortLike {
  readable: ReadableStream<Uint8Array> | null = null;
  writable: WritableStream<Uint8Array> | null = null;
  private board: SimBoard;
  private portIndex: number;
  private role: number;
  private mode: string;
  private controller: ReadableStreamDefaultController<Uint8Array> | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private opened = false;
  private closed = false;
  private unplugged = false;
  private writerCount = 0;

  constructor(board: SimBoard, role = 1, mode = 'ok') {
    this.board = board;
    this.role = role;
    this.mode = mode;
    const idx = board.portIndexFor(role);
    if (idx === null) throw new Error('fake serial board has no role ' + role);
    this.portIndex = idx;
    fakePorts.push(this);
  }

  private createStreams(): void {
    this.readable = new ReadableStream<Uint8Array>({
      start: (controller) => {
        this.controller = controller;
      },
      cancel: () => {
        this.stopTimer();
      }
    });
    this.writable = new WritableStream<Uint8Array>({
      write: (chunk) => {
        if (!this.opened || this.closed || this.unplugged) throw new Error('fake serial port not open');
        this.writerCount++;
        this.pump();
        const out = this.board.process(this.portIndex, chunk);
        if (out.length > 0) this.enqueue(out);
      }
    });
  }

  private pump(): void {
    if (!this.opened || this.unplugged) return;
    this.board.poll();
    const out = this.board.takeOutput(this.portIndex);
    if (out.length > 0) this.enqueue(out);
  }

  private enqueue(chunk: Uint8Array): void {
    try {
      this.controller?.enqueue(chunk.slice());
    } catch {
      // stream already closed
    }
  }

  private stopTimer(): void {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  async open(): Promise<void> {
    // A closed fake port may be re-opened by a fresh SerialTransport (real Web Serial ports support this too).
    this.closed = false;
    this.unplugged = false;
    this.opened = true;
    this.controller = null;
    this.createStreams();
    this.stopTimer();
    this.timer = setInterval(() => this.pump(), 4);
  }

  async close(): Promise<void> {
    this.closed = true;
    this.opened = false;
    this.stopTimer();
    try {
      this.controller?.close();
    } catch {
      // ignore
    }
    this.controller = null;
    try {
      this.readable = null;
      this.writable = null;
    } catch {
      // ignore
    }
  }

  /** Test seam: simulate an abrupt cable unplug (stream error + board power-cycle). */
  simulateUnplug(): void {
    if (!this.opened && !this.unplugged) return;
    this.unplugged = true;
    this.opened = false;
    this.closed = true;
    this.stopTimer();
    try {
      this.controller?.error(new Error('simulated cable unplug'));
    } catch {
      // ignore
    }
    this.controller = null;
    // A physically unplugged board loses its session; power-cycle the virtual board so a later reconnect sees idle.
    try {
      this.board.reset((this.board.boot + 1) >>> 0);
    } catch {
      // ignore
    }
  }

  /** Close the readable stream without a fault (used by teardown). */
  async disconnectStream(): Promise<void> {
    this.stopTimer();
    try {
      this.controller?.close();
    } catch {
      // ignore
    }
  }

  getInfo(): { usbVendorId: number; usbProductId: number } {
    return { usbVendorId: 0x0483, usbProductId: 0x5740 };
  }

  getBoard(): SimBoard {
    return this.board;
  }

  snapshot(): FakeSerialBoardSnapshot {
    const hex = Array.from(this.board.uid).map((b) => b.toString(16).padStart(2, '0')).join('').toUpperCase();
    const boardSnap = this.board.snapshot();
    return {
      mode: this.mode,
      uidHex: hex,
      role: this.role,
      opened: this.opened,
      connected: this.opened && !this.unplugged && this.writerCount > 0,
      sent: this.board.sent,
      acquired: this.board.acquired,
      startCount: this.board.startCount,
      stopCount: this.board.stopCount,
      state: this.board.state,
      sid: this.board.sid,
      boot: this.board.boot,
      hwRevision: this.board.hwRevision,
      appVersion: this.board.appVersion,
      profileId: boardSnap.profileId,
      profileN: boardSnap.profileN,
      tableVersion: boardSnap.tableVersion,
      target: boardSnap.identity?.target ?? null,
      observed: boardSnap.identity?.observed ?? null,
      identityStatus: boardSnap.identity?.status ?? null,
      layoutId: boardSnap.identity?.layoutId ?? null,
      firmwareVersion: this.board.appVersion
    };
  }
}

const fakePorts: FakeSerialPort[] = [];

export function fakeSerialSnapshot(): FakeSerialBoardSnapshot[] {
  return fakePorts.map((p) => p.snapshot());
}

export function unplugFakeSerialPorts(role?: number, mode?: string): number {
  let n = 0;
  for (const p of fakePorts) {
    const snap = p.snapshot();
    if (role !== undefined && snap.role !== role) continue;
    if (mode !== undefined && snap.mode !== mode) continue;
    if (!snap.opened) continue;
    p.simulateUnplug();
    n++;
  }
  return n;
}

export type FakeSerialMode =
  | 'ok' | 'usb2' | 'ok_b' | 'conflict' | 'untrusted' | 'cancel' | 'deny' | 'busy' | 'driver' | 'spoof' | 'unknown'
  // V1.1 (dual-firmware / profile) stand-ins. 旧 'ok' 等仍为无 0x22/0x23 的 legacy 行为。
  | 'v11h743' | 'v11h743usb2' | 'v11h743usb2boot' | 'v11h750' | 'v11conflict' | 'v11unverified' | 'v11legacy102'
  | 'v11flash128' | 'v11flash2048' | 'v11badlayout' | 'v11badrev';

/** Build the scripted requestPort outcome for tests. */
export function requestFakeSerialPort(mode: FakeSerialMode): SerialPortLike {
  if (mode === 'cancel') throw new DOMException('No port selected', 'NotFoundError');
  if (mode === 'deny') throw new DOMException('Serial permission denied', 'SecurityError');
  if (mode === 'busy') throw new DOMException('Port is busy', 'NetworkError');
  // Driver/port-open failures are not the same as a busy port: use a plain Error so classification maps to 'driver'.
  if (mode === 'driver') throw new Error('Could not open serial port (driver missing or port unavailable)');
  // USB2 stand-in starts at sid 28 so a switched session is distinguishable from the USB1 session (sid 9).
  if (mode === 'usb2') return new FakeSerialPort(makeL1Sim({ name: 'L1-A USB2', nextSid: 28 }), 2, 'usb2');
  // L1-B uses a distinct starting session id (18) so parallel sessions are visually distinguishable in traffic evidence.
  if (mode === 'ok_b') return new FakeSerialPort(makeL1Sim({ uid: uidFromText('L1-B'), name: 'L1-B USB1', nextSid: 18 }), 1, 'ok_b');
  // Same complete UID as L1-A but a contradictory hardware revision: must be rejected as an identity conflict.
  if (mode === 'conflict') return new FakeSerialPort(makeL1Sim({ name: 'L1-A USB2 conflict', hwRevision: 'V2-mini' }), 2, 'conflict');
  // Full-length but invalid UID (all zeros): connect may be allowed read/write, but never fixed/merged.
  if (mode === 'untrusted') return new FakeSerialPort(makeL1Sim({ uid: new Uint8Array(12), name: 'L1-A untrusted' }), 1, 'untrusted');
  if (mode === 'spoof') return new FakeSerialPort(makeSim32(), 1, 'spoof');
  // V1.1 H743VI consistent identity, official build (7 USB profiles / UART id 1 only).
  // v11h743 and v11h743usb2 share UID/boot/version/target/layout so two ports can be merged by the workbench.
  if (mode === 'v11h743') return new FakeSerialPort(makeL1V11Sim({ uid: uidFromText('L1-H743'), name: 'L1-H743 USB1' }), 1, 'v11h743');
  if (mode === 'v11h743usb2') return new FakeSerialPort(makeL1V11Sim({ uid: uidFromText('L1-H743'), name: 'L1-H743 USB2', firstSid: 28 }), 2, 'v11h743usb2');
  // Same UID/role/target/flash as v11h743 USB2 but a different boot (124): must be rejected as a dual-port identity conflict.
  if (mode === 'v11h743usb2boot') return new FakeSerialPort(makeL1V11Sim({ uid: uidFromText('L1-H743'), name: 'L1-H743 USB2 boot124', boot: 124, firstSid: 28 }), 2, 'v11h743usb2boot');
  // Identity evidence negatives for display/regression: capacity contradiction, unsupported layout and unsupported REV_ID.
  if (mode === 'v11flash128') return new FakeSerialPort(makeL1V11Sim({ uid: uidFromText('L1-FLASH128'), name: 'L1 H743 flash128', flashKiB: 128 }), 1, 'v11flash128');
  if (mode === 'v11flash2048') return new FakeSerialPort(makeL1V11Sim({ uid: uidFromText('L1-FLASH2048'), name: 'L1 H750 flash2048', target: 1, observed: 1, identityStatus: 1, flashKiB: 2048 }), 1, 'v11flash2048');
  if (mode === 'v11badlayout') return new FakeSerialPort(makeL1V11Sim({ uid: uidFromText('L1-LAYOUT2'), name: 'L1 layout2', layoutId: 2 }), 1, 'v11badlayout');
  if (mode === 'v11badrev') return new FakeSerialPort(makeL1V11Sim({ uid: uidFromText('L1-REV3003'), name: 'L1 rev3003', revId: 0x3003 }), 1, 'v11badrev');
  // V1.1 H750VB consistent identity (target=observed=1, flash 128 KiB).
  if (mode === 'v11h750') return new FakeSerialPort(makeL1V11Sim({ target: 1, observed: 1, identityStatus: 1, flashKiB: 128, uid: uidFromText('L1-H750'), name: 'L1-H750 USB1' }), 1, 'v11h750');
  // V1.1 identity conflict: target H743 (2), observed H750VB (1), status conflict (2); ready=0.
  if (mode === 'v11conflict') return new FakeSerialPort(makeL1V11Sim({ target: 2, observed: 1, identityStatus: 2, flashKiB: 128, uid: uidFromText('L1-CONFLICT'), name: 'L1 conflict USB1' }), 1, 'v11conflict');
  // V1.1 identity unverified: observed unknown (0), status 0, flash unknown; ready=0.
  if (mode === 'v11unverified') return new FakeSerialPort(makeL1V11Sim({ target: 2, observed: 0, identityStatus: 0, flashKiB: 0, uid: uidFromText('L1-UNVERIFIED'), name: 'L1 unverified USB1' }), 1, 'v11unverified');
  // Legacy 1.0.2 firmware: no 0x22/0x23; old START only and no new commands.
  if (mode === 'v11legacy102') return new FakeSerialPort(makeL1Legacy102Sim({ uid: uidFromText('L1-LEGACY102'), name: 'L1-1.0.2 USB1' }), 1, 'v11legacy102');
  if (mode === 'unknown') {
    const board = new SimBoard({
      model: 2,
      uid: uidFromText('UNKNOWN-TEST'),
      rows: 4,
      cols: 4,
      boot: 123,
      minor: 1,
      fmt: 1,
      mapId: 1,
      roles: [1],
      maxAcqMhz: 10000,
      maxPortMhz: 10000,
      caps: 3,
      nextSid: 8,
      name: 'UNKNOWN-4x4'
    });
    return new FakeSerialPort(board, 1, 'unknown');
  }
  return new FakeSerialPort(makeL1Sim({ name: 'L1-A USB1' }), 1, 'ok');
}
