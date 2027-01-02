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
export const START_PROFILE_SIZE = 12;
export const PROFILE_STATUS_SIZE = 32;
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
export const T_START_PROFILE = 0x08;
export const T_GET_PROFILE_STATUS = 0x09;
export const T_DATA = 0x40;
export const T_ACK = 0x80;
export const T_INFO = 0x81;
export const T_STATUS = 0x85;
export const T_TEMP = 0x87;
export const T_PROFILE_STATUS = 0x89;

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
export const MODE_U = 4;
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
export const TLV_IDENTITY = 0x22;
export const TLV_PROFILES = 0x23;
export const TLV_BIDIR_META = 0x10;
export const TLV_BIDIR_ROWS = 0x11;
export const TLV_BIDIR_COLS = 0x12;
export const TLV_BIDIR_LIMITS = 0x13;

// V1.1 identity / profile enumerations (02_通信与协议/10_双固件与精测档_V1.1增量.md §2–§3).
// V1.1 身份与连续档枚举（字段字典 B_返修02 §1–§3）。
export const TARGET_UNKNOWN = 0;
export const TARGET_H750 = 1;
export const TARGET_H743 = 2;
export const OBSERVED_UNKNOWN = 0;
export const OBSERVED_H750 = 1;
export const OBSERVED_H743 = 2;
export const IDENTITY_UNVERIFIED = 0;
export const IDENTITY_CONSISTENT = 1;
export const IDENTITY_CONFLICT = 2;
export const PROFILE_FLAG_UNIPOLAR = 1;
export const PROFILE_FLAG_EXPERIMENTAL = 2;
export const PROFILE_FLAG_AGGREGATE = 4;
export const PROFILE_FLAG_RESERVED_MASK = 0xf8;

/** 64-bit span rule boundary: span_us * actual_mhz (u64) must be <= 1e9. */
/** 跨度规则：span_us × actual_mhz 的 64 位乘积不得超过 1_000_000_000，等于合法。 */
export const PROFILE_SPAN_PRODUCT_LIMIT = 1_000_000_000n;
/** Design ceiling above which experimental profiles (F/U) may be announced. */
/** 实验构建判定阈值：F/U 的实际 mHz 均高于 500000，故 max_acq>500000 才可能公告。 */
export const PROFILE_EXPERIMENTAL_BUILD_MIN_ACQ_MHZ = 500001;

export const FIXED_PAYLOAD: Record<number, number> = {
  [T_GET_INFO]: 0,
  [T_START]: START_SIZE,
  [T_STOP]: 0,
  [T_PING]: 0,
  [T_GET_STATUS]: 0,
  [T_START_DIR]: START_DIR_SIZE,
  [T_GET_TEMP]: 0,
  [T_START_PROFILE]: START_PROFILE_SIZE,
  [T_GET_PROFILE_STATUS]: 0,
  [T_ACK]: ACK_SIZE,
  [T_STATUS]: STATUS_SIZE,
  [T_PROFILE_STATUS]: PROFILE_STATUS_SIZE
};

export const TYPE_NAMES: Record<number, string> = {
  [T_GET_INFO]: 'GET_INFO',
  [T_START]: 'START',
  [T_STOP]: 'STOP',
  [T_PING]: 'PING',
  [T_GET_STATUS]: 'GET_STATUS',
  [T_START_DIR]: 'START_DIR',
  [T_GET_TEMP]: 'GET_TEMP',
  [T_START_PROFILE]: 'START_PROFILE',
  [T_GET_PROFILE_STATUS]: 'GET_PROFILE_STATUS',
  [T_DATA]: 'DATA',
  [T_ACK]: 'ACK',
  [T_INFO]: 'INFO',
  [T_STATUS]: 'STATUS',
  [T_TEMP]: 'TEMP',
  [T_PROFILE_STATUS]: 'PROFILE_STATUS'
};

export function modeName(mode: number): string {
  return mode === MODE_B ? 'B' : mode === MODE_P2 ? 'P2' : mode === MODE_F ? 'F' : mode === MODE_U ? 'U' : String(mode);
}
export function directionName(direction: number): string {
  return direction === DIR_REV ? 'REV' : 'FWD';
}
export function roleName(role: number): string {
  return role === ROLE_USB ? 'USB1' : role === ROLE_UART ? 'USB2' : 'role ' + role;
}
