import type { SimBoard } from '../sim/simBoard';
import type { Transport } from './transport';

/** Transport adapter for a SimBoard; bytes still pass through StreamParser and encodeFrame. */
export class SimTransport implements Transport {
  readonly kind = 'sim' as const;
  role: number;
  label: string;
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  readonly board: SimBoard;
  private portIndex: number;
  private closed = false;

  constructor(board: SimBoard, role = 1) {
    this.board = board;
    this.role = role;
    const idx = board.portIndexFor(role);
    if (idx === null) throw new Error('SimBoard has no port for role ' + role);
    this.portIndex = idx;
    this.label = board.name;
  }

  async open(): Promise<void> {
    this.closed = false;
  }

  setRole(role: number): void {
    const idx = this.board.portIndexFor(role);
    if (idx === null) throw new Error('SimBoard has no port for role ' + role);
    this.role = role;
    this.portIndex = idx;
  }

  dropNextFrames(count: number): void {
    this.board.dropNextFrames(count);
  }

  async write(bytes: Uint8Array): Promise<void> {
    if (this.closed) throw new Error('transport closed');
    // Use the board's internal monotonic clock; feed also polls once.
    this.board.feed(this.portIndex, bytes);
    this.drain();
  }

  poll(): void {
    if (this.closed) return;
    this.board.poll();
    this.drain();
  }

  private drain(): void {
    const out = this.board.takeOutput(this.portIndex);
    if (out.length > 0) this.onData?.(out);
  }

  async close(): Promise<void> {
    this.closed = true;
  }
}
