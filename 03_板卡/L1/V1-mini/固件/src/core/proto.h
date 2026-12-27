/* L1 V1-mini 固件 - V1 协议公共定义（与硬件无关，主机与目标共用）。
 * 线协议基线：02_通信与协议/03_通信协议_V1.md + minor=1 温度扩展。
 * 此文件不依赖 STM32 头文件；同一份代码在 PC 测试和目标固件中编译。
 */
#ifndef L1_PROTO_H
#define L1_PROTO_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PROTO_MAJOR              1u
#define PROTO_HEADER_LEN         16u
#define PROTO_CRC_LEN            2u
#define PROTO_MIN_FRAME_LEN      (PROTO_HEADER_LEN + PROTO_CRC_LEN)
#define PROTO_MAX_PAYLOAD        1024u
#define PROTO_PARSER_CAP         1100u
#define PROTO_L1_DATA_PAYLOAD    288u
#define PROTO_L1_DATA_FRAME_LEN  306u
#define PROTO_INVALID_OFFSET     0xFFFFu

/* 主机 -> 板 */
#define PROTO_GET_INFO     0x01u
#define PROTO_START        0x02u
#define PROTO_STOP         0x03u
#define PROTO_PING         0x04u
#define PROTO_GET_STATUS   0x05u
#define PROTO_GET_TEMP     0x07u

/* 板 -> 主机 */
#define PROTO_DATA         0x40u
#define PROTO_ACK          0x80u
#define PROTO_INFO         0x81u
#define PROTO_STATUS       0x85u
#define PROTO_TEMP         0x87u

/* ACK result */
#define PROTO_ACK_OK             0u
#define PROTO_ACK_BUSY           1u
#define PROTO_ACK_BAD_SESSION    2u
#define PROTO_ACK_RATE_LIMIT     3u
#define PROTO_ACK_UNSUPPORTED    4u
#define PROTO_ACK_NOT_READY      5u
#define PROTO_ACK_BAD_ARGUMENT   6u
#define PROTO_ACK_FAULT          7u

/* 温度 TLVs / source ids / status */
#define PROTO_TLV_VERSION         1u
#define PROTO_TLV_HARDWARE        2u
#define PROTO_TLV_MODES           3u
#define PROTO_TLV_TEMP            0x20u
#define PROTO_TEMP_SOURCE_MCU     1u
#define PROTO_TEMP_KIND_MCU       1u
#define PROTO_TEMP_PERIOD_MS      1000u

#define PROTO_TEMP_VALID          0u
#define PROTO_TEMP_INIT           1u
#define PROTO_TEMP_ABSENT         2u
#define PROTO_TEMP_FAULT          3u
#define PROTO_TEMP_CAL_ERROR      4u
#define PROTO_TEMP_RANGE_ERROR    5u
#define PROTO_TEMP_STALE          6u

#define PROTO_TEMP_ENTRY_LEN      8u
#define PROTO_TEMP_DESC_LEN       4u

typedef struct proto_frame {
    uint8_t  type;
    uint16_t length;
    uint16_t sid;
    uint32_t seq;
    uint32_t t_us;
    uint8_t  payload[PROTO_PARSER_CAP]; /* populated by parser, zero-padded */
} proto_frame_t;

typedef struct proto_parser {
    uint8_t  buf[PROTO_PARSER_CAP];
    uint16_t len;
    uint32_t last_rx_ms;
    uint32_t crc_errors;
    uint32_t header_errors;
    uint32_t expired;
    uint32_t frames;
    uint16_t data_len;  /* expected DATA payload; 0 = don't enforce */
} proto_parser_t;

/* --- little-endian helpers -------------------------------------------------- */
static inline uint16_t proto_rd16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8));
}
static inline uint32_t proto_rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline void proto_wr16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}
static inline void proto_wr32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)(v >> 24);
}

/* --- CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflect, xorout 0 --- */
uint16_t proto_crc16(const uint8_t *data, size_t len);

/* Write the 16-byte header (magic, major=1, type, payload length, sid, seq, t_us).
 * Returns PROTO_HEADER_LEN. Caller must leave payload_len bytes after it. */
size_t proto_frame_header(uint8_t *frame, uint8_t type, uint16_t payload_len,
                          uint16_t sid, uint32_t seq, uint32_t t_us);
/* Write CRC at frame[PROTO_HEADER_LEN + payload_len] and return full frame length. */
size_t proto_frame_seal(uint8_t *frame, uint16_t payload_len);

/* Parser for one physical link. feed() may be called with arbitrary chunks. */
void proto_parser_reset(proto_parser_t *p);
void proto_parser_feed(proto_parser_t *p, const uint8_t *data, size_t n, uint32_t now_ms);
/* Returns 1 and fills *out when one complete, CRC-valid frame is available.
 * Unknown types with valid CRC are returned too; caller decides to ignore. */
int  proto_parser_next(proto_parser_t *p, proto_frame_t *out);
/* Drop a stalled partial header after timeout (caller sets timeout). */
int  proto_parser_expire(proto_parser_t *p, uint32_t now_ms, uint32_t timeout_ms);

/* True when (type,length,sid) is a structurally valid wire frame. */
int proto_length_ok(uint8_t type, uint16_t length, uint16_t sid, uint16_t data_len);

#ifdef __cplusplus
}
#endif
#endif /* L1_PROTO_H */
