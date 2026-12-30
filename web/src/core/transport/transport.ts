// Shared transport contract for simulators and Web Serial.
// 模拟器与 Web Serial 共用传输接口；两者都必须经过同一协议解析器与状态机。
export interface Transport {
  kind: 'sim' | 'serial';
  role: number;
  label?: string;
  onData: ((chunk: Uint8Array) => void) | null;
  onFatal: ((reason: string) => void) | null;
  open(): Promise<void>;
  write(bytes: Uint8Array): Promise<void>;
  /** Called periodically by the runtime for virtual transports; serial reads are push-driven. */
  poll(): void;
  close(): Promise<void>;
  /** Simulator-only: switch the active virtual port while idle. */
  setRole?(role: number): void;
  /** Simulator-only: drop injection for acceptance tests. */
  dropNextFrames?(count: number): void;
}

export class TransportError extends Error {
  constructor(message: string, readonly code: string) {
    super(message);
    this.name = 'TransportError';
  }
}
