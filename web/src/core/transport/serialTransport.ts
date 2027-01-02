import type { Transport } from './transport';

// Minimal Web Serial shapes (not in the standard DOM lib).
export interface SerialPortLike {
  readable: ReadableStream<Uint8Array> | null;
  writable: WritableStream<Uint8Array> | null;
  open(options: {
    baudRate: number;
    dataBits?: 7 | 8;
    stopBits?: 1 | 2;
    parity?: 'none' | 'even' | 'odd';
    bufferSize?: number;
    flowControl?: 'none' | 'hardware';
  }): Promise<void>;
  close(): Promise<void>;
  forget?(): Promise<void>;
  getInfo?(): { usbVendorId?: number; usbProductId?: number };
}

/**
 * Web Serial transport: single reader + single writer, explicit lock release, ordered close.
 * Web Serial 传输：唯一读锁/写锁，明确释放顺序；字节交给与模拟器相同的 StreamParser。
 */
export class SerialTransport implements Transport {
  readonly kind = 'serial' as const;
  role = 1;
  label = 'Web Serial';
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  /** Observation tap: called after each frame write succeeds (actual bytes on the wire). */
  onWrite: ((bytes: Uint8Array) => void) | null = null;
  private port: SerialPortLike;
  private reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
  private writer: WritableStreamDefaultWriter<Uint8Array> | null = null;
  private readLoopPromise: Promise<void> | null = null;
  private closing = false;
  private opened = false;
  private writeChain: Promise<void> = Promise.resolve();
  readonly baudRate: number;

  constructor(port: SerialPortLike, options: { baudRate?: number; role?: number } = {}) {
    this.port = port;
    this.baudRate = options.baudRate ?? 115200;
    this.role = options.role ?? 1;
  }

  async open(): Promise<void> {
    if (this.opened) return;
    this.closing = false;
    try {
      await this.port.open({
        baudRate: this.baudRate,
        dataBits: 8,
        stopBits: 1,
        parity: 'none',
        bufferSize: 65536,
        flowControl: 'none'
      });
    } catch (error) {
      // Some ports reject optional options; retry with baudRate only once.
      // 某些平台只接受 baudRate；仅重试一次。
      try {
        await this.port.open({ baudRate: this.baudRate });
      } catch {
        throw error;
      }
    }
    if (!this.port.readable || !this.port.writable) {
      throw new Error('Serial port opened without readable/writable streams');
    }
    this.writer = this.port.writable.getWriter();
    this.opened = true;
    this.readLoopPromise = this.readLoop();
  }

  private async readLoop(): Promise<void> {
    let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
    try {
      while (!this.closing && this.port.readable) {
        reader = this.port.readable.getReader();
        this.reader = reader;
        try {
          while (!this.closing) {
            const { value, done } = await reader.read();
            if (done) break;
            // Chunks are arbitrary byte slices: headers/CRCs/frames may span reads or share one read.
            // They are forwarded unchanged to the runtime's single StreamParser, which reassembles frames.
            // 每次 read 可能是任意字节切片：帧头/CRC/整帧可跨块或粘包；原样交给运行时唯一的 StreamParser 重组。
            if (value && value.byteLength > 0) this.onData?.(value.slice());
          }
        } catch (error) {
          if (!this.closing) {
            this.onFatal?.(error instanceof Error ? error.message : String(error));
          }
          break;
        } finally {
          try {
            reader.releaseLock();
          } catch {
            // ignore
          }
          if (this.reader === reader) this.reader = null;
        }
        // If the stream closed on its own without us closing, this is a disconnect.
        if (!this.closing) {
          this.onFatal?.('serial stream closed unexpectedly');
          break;
        }
      }
    } finally {
      this.reader = null;
    }
  }

  private async writeNow(bytes: Uint8Array): Promise<void> {
    const writer = this.writer;
    if (!writer || this.closing) throw new Error('Serial port is not open for writing');
    await writer.write(bytes);
    try {
      this.onWrite?.(bytes.slice());
    } catch {
      // Observation must never break the protocol path.
    }
  }

  /** Current Web Serial port object (needed for explicit control switching / reconnect on a stored port). */
  getPort(): SerialPortLike {
    return this.port;
  }

  async write(bytes: Uint8Array): Promise<void> {
    // Serialize writes; never have two pending writes on the same port.
    // 串行化写入，避免同端口并发写。
    const run = this.writeChain.then(() => this.writeNow(bytes));
    this.writeChain = run.then(
      () => undefined,
      () => undefined
    );
    return run;
  }

  poll(): void {
    // Push-driven transport; reading is performed by readLoop.
  }

  async close(): Promise<void> {
    if (this.closing) return;
    this.closing = true;
    // Release reader lock first so port.close() is not blocked by a pending read.
    try {
      if (this.reader) await this.reader.cancel().catch(() => undefined);
    } catch {
      // ignore
    }
    try {
      await this.readLoopPromise?.catch(() => undefined);
    } catch {
      // ignore
    }
    try {
      if (this.writer) {
        try {
          await this.writer.close();
        } catch {
          try {
            await this.writer.abort();
          } catch {
            // ignore
          }
        }
        try {
          this.writer.releaseLock();
        } catch {
          // ignore
        }
        this.writer = null;
      }
    } finally {
      try {
        if (this.opened) await this.port.close();
      } catch {
        // Closing an already-unplugged port may throw; no further action.
      }
      this.opened = false;
    }
  }
}
