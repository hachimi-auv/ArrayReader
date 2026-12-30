import type { SerialPortLike } from '../transport/serialTransport';
import { requestFakeSerialPort, type FakeSerialMode } from './fakeSerial';
import { detectCapabilities } from '../../app/capabilities';

export interface SerialApiLike {
  requestPort(options?: { filters?: Array<{ usbVendorId?: number; usbProductId?: number }> }): Promise<SerialPortLike>;
  getPorts?(): Promise<SerialPortLike[]>;
}

export function getSerialApi(): SerialApiLike | null {
  if (typeof navigator === 'undefined') return null;
  const nav = navigator as Navigator & { serial?: SerialApiLike };
  if (nav.serial && typeof nav.serial.requestPort === 'function') return nav.serial;
  return null;
}

export function canUseRealSerial(): boolean {
  if (typeof window !== 'undefined' && window.__ARRAYREADER_TEST__?.serialMode) return true;
  return detectCapabilities().serial;
}

/**
 * Request a port only from a user gesture. Uses the test stand-in when the hook is present.
 * 仅在用户点击后调用 requestPort；测试钩子存在时返回串口替身，不访问真实设备。
 */
export async function requestPortForConnect(): Promise<SerialPortLike> {
  const hook = typeof window !== 'undefined' ? window.__ARRAYREADER_TEST__ : undefined;
  if (hook?.serialMode) {
    return requestFakeSerialPort(hook.serialMode as FakeSerialMode);
  }
  if (!window.isSecureContext) throw new DOMException('Web Serial requires HTTPS or localhost', 'SecurityError');
  const api = getSerialApi();
  if (!api) throw new DOMException('Web Serial is not supported', 'NotSupportedError');
  return api.requestPort();
}

export type SerialConnectErrorKind = 'cancelled' | 'permission' | 'busy' | 'driver' | 'unsupported' | 'insecure' | 'unknown';

export function classifySerialRequestError(error: unknown): { kind: SerialConnectErrorKind; detail: string } {
  const detail = error instanceof Error ? error.message : String(error);
  if (!error || typeof error !== 'object') return { kind: 'unknown', detail };
  const name = (error as { name?: string }).name ?? '';
  if (name === 'NotFoundError' || name === 'AbortError') return { kind: 'cancelled', detail };
  if (name === 'SecurityError' || name === 'NotAllowedError') return { kind: 'permission', detail };
  if (name === 'NetworkError' || name === 'InvalidStateError' || name === 'ConstraintError') return { kind: 'busy', detail };
  if (name === 'NotSupportedError' || name === 'TypeError') return { kind: 'unsupported', detail };
  if (typeof window !== 'undefined' && !window.isSecureContext) return { kind: 'insecure', detail };
  return { kind: 'driver', detail };
}
