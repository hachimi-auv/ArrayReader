// ArrayReader protocol V1.0 + documented V1.1 draft constants.
// 协议 V1.0 与文档化 V1.1 草案常量。字段布局见 02_通信与协议/03_通信协议_V1.md。
export const MAGIC_0 = 0xa5;
export const MAGIC_1 = 0x5a;
export const MAJOR = 1;
export const HEADER_SIZE = 16;
export const CRC_SIZE = 2;
export const INFO_FIXED_SIZE = 40;
export const INFO_MAX_SIZE = 1024;
export const START_SIZE = 12;
export const ACK_SIZE = 8;
export const STATUS_SIZE = 36;
export const START_DIR_SIZE = 24;
export const TEMP_HEAD_SIZE = 5;
export const TEMP_ENTRY_SIZE = 8;
export const TEMP_DESC_SIZE = 4;
export const BIDIR_META_SIZE = 10;
export const BIDIR_LIMIT_SIZE = 6;
export const MAX_U16 = 0xffff;
export const MAX_U32 = 0xffffffff;

export const T_GET_INFO = 0x01;
export const T_START = 0x02;
export const T_STOP = 0x03;
export const T_PING = 0x04;
export const T_GET_STATUS = 0x05;
export const T_START_DIR = 0x06;
export const T_GET_TEMP = 0x07;
export const T_DATA = 0x40;
export const T_ACK = 0x80;
export const T_INFO = 0x81;
export const T_STATUS = 0x85;
export const T_TEMP = 0x87;

export const ACK_OK = 0;
export const ACK_BUSY = 1;
export const ACK_BAD_SESSION = 2;
export const ACK_RATE_LIMIT = 3;
export const ACK_UNSUPPORTED = 4;
export const ACK_NOT_READY = 5;
export const ACK_BAD_ARGUMENT = 6;
export const ACK_FAULT = 7;

export const MODE_B = 1;
export const MODE_P2 = 2;
export const MODE_F = 3;
export const DIR_FWD = 1;
export const DIR_REV = 2;
export const ROLE_USB = 1;
export const ROLE_UART = 2;

export const CAP_SINGLE = 1 << 0;
export const CAP_CONTINUOUS = 1 << 1;
export const CAP_HIGH_SPEED = 1 << 2;
export const CAP_EXT_SYNC = 1 << 3;

export const MODEL_L1 = 1;
export const MODEL_SIM = 0xff01;

export const TLV_VERSION = 1;
export const TLV_HARDWARE = 2;
export const TLV_MODE_TABLE = 3;
export const TLV_TEMP = 0x20;
export const TLV_BIDIR_META = 0x10;
export const TLV_BIDIR_ROWS = 0x11;
export const TLV_BIDIR_COLS = 0x12;
export const TLV_BIDIR_LIMITS = 0x13;

export const FIXED_PAYLOAD: Record<number, number> = {
  [T_GET_INFO]: 0,
  [T_START]: START_SIZE,
  [T_STOP]: 0,
  [T_PING]: 0,
  [T_GET_STATUS]: 0,
  [T_START_DIR]: START_DIR_SIZE,
  [T_GET_TEMP]: 0,
  [T_ACK]: ACK_SIZE,
  [T_STATUS]: STATUS_SIZE
};

export const TYPE_NAMES: Record<number, string> = {
  [T_GET_INFO]: 'GET_INFO',
  [T_START]: 'START',
  [T_STOP]: 'STOP',
  [T_PING]: 'PING',
  [T_GET_STATUS]: 'GET_STATUS',
  [T_START_DIR]: 'START_DIR',
  [T_GET_TEMP]: 'GET_TEMP',
  [T_DATA]: 'DATA',
  [T_ACK]: 'ACK',
  [T_INFO]: 'INFO',
  [T_STATUS]: 'STATUS',
  [T_TEMP]: 'TEMP'
};

export function modeName(mode: number): string {
  return mode === MODE_B ? 'B' : mode === MODE_P2 ? 'P2' : mode === MODE_F ? 'F' : String(mode);
}
export function directionName(direction: number): string {
  return direction === DIR_REV ? 'REV' : 'FWD';
}
export function roleName(role: number): string {
  return role === ROLE_USB ? 'USB1' : role === ROLE_UART ? 'USB2' : 'role ' + role;
}
