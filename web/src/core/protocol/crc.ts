// CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, xorout 0.
// ASCII "123456789" → 0x29B1. Equivalent to Python binascii.crc_hqx(data, 0xffff).
// 与桌面 protocol.py 一致的 CRC-16/CCITT-FALSE 实现。
const table = new Uint16Array(256);
for (let i = 0; i < 256; i++) {
  let crc = i << 8;
  for (let bit = 0; bit < 8; bit++) {
    crc = (crc & 0x8000) !== 0 ? ((crc << 1) ^ 0x1021) & 0xffff : (crc << 1) & 0xffff;
  }
  table[i] = crc;
}

export function crc16(data: Uint8Array, offset = 0, length = data.length - offset): number {
  let crc = 0xffff;
  const end = offset + length;
  for (let i = offset; i < end; i++) {
    crc = ((crc << 8) & 0xffff) ^ table[((crc >>> 8) ^ data[i]!) & 0xff]!;
  }
  return crc & 0xffff;
}

/** CRC over multiple byte chunks (for incremental tests). */
export function crc16Chunks(chunks: Uint8Array[]): number {
  let crc = 0xffff;
  for (const data of chunks) {
    for (let i = 0; i < data.length; i++) {
      crc = ((crc << 8) & 0xffff) ^ table[((crc >>> 8) ^ data[i]!) & 0xff]!;
    }
  }
  return crc & 0xffff;
}
