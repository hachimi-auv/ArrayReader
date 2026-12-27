/* ZH: L1 V1-mini 固件——V1 协议公共定义（与硬件无关，主机与目标共用）。
 *     线协议基线：02_通信与协议/03_通信协议_V1.md + minor=1 温度扩展。
 *     此文件不依赖 STM32 头文件；同一份代码在 PC 测试和目标固件中编译。
 * EN: L1 V1-mini firmware - public V1 protocol definitions (hardware-independent, shared by host and target).
 *     Wire-protocol baseline: 02_通信与协议/03_通信协议_V1.md + minor=1 temperature extension.
 *     This file depends on no STM32 header; the same code builds in PC tests and target firmware.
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

/* ZH: 主机 -> 板。 EN: Host -> board. */
#define PROTO_GET_INFO     0x01u
#define PROTO_START        0x02u
#define PROTO_STOP         0x03u
#define PROTO_PING         0x04u
#define PROTO_GET_STATUS   0x05u
#define PROTO_GET_TEMP     0x07u

/* ZH: 板 -> 主机。 EN: Board -> host. */
#define PROTO_DATA         0x40u
#define PROTO_ACK          0x80u
#define PROTO_INFO         0x81u
#define PROTO_STATUS       0x85u
#define PROTO_TEMP         0x87u

/* ZH: ACK 结果码。 EN: ACK result codes. */
#define PROTO_ACK_OK             0u
#define PROTO_ACK_BUSY           1u
#define PROTO_ACK_BAD_SESSION    2u
#define PROTO_ACK_RATE_LIMIT     3u
#define PROTO_ACK_UNSUPPORTED    4u
#define PROTO_ACK_NOT_READY      5u
#define PROTO_ACK_BAD_ARGUMENT   6u
#define PROTO_ACK_FAULT          7u

/* ZH: 温度 TLV / 源 ID / 状态码。 EN: Temperature TLVs / source IDs / status codes. */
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
    uint8_t  payload[PROTO_PARSER_CAP]; /* ZH: 由解析器填充，不足补零。 EN: populated by the parser, zero-padded. */
} proto_frame_t;

typedef struct proto_parser {
    uint8_t  buf[PROTO_PARSER_CAP];
    uint16_t len;
    uint32_t last_rx_ms;
    uint32_t crc_errors;
    uint32_t header_errors;
    uint32_t expired;
    uint32_t frames;
    uint16_t data_len;  /* ZH: 期望的 DATA 载荷长度；0=不强制。 EN: expected DATA payload; 0 = don't enforce. */
} proto_parser_t;

/* ZH: 小端读写辅助。 EN: little-endian helpers. */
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

/* ZH: CRC-16/CCITT-FALSE，多项式 0x1021，初值 0xFFFF，不反射，xorout 0。
 * EN: CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflect, xorout 0. */
uint16_t proto_crc16(const uint8_t *data, size_t len);

/* ZH: 写 16 字节头（magic、major=1、type、载荷长度、sid、seq、t_us）。
 *     返回 PROTO_HEADER_LEN；调用方须在其后预留 payload_len 字节。
 * EN: Write the 16-byte header (magic, major=1, type, payload length, sid, seq, t_us).
 *     Returns PROTO_HEADER_LEN; the caller must leave payload_len bytes after it. */
size_t proto_frame_header(uint8_t *frame, uint8_t type, uint16_t payload_len,
                          uint16_t sid, uint32_t seq, uint32_t t_us);
/* ZH: 把 CRC 写到 frame[PROTO_HEADER_LEN + payload_len]，并返回完整帧长度。
 * EN: Write CRC at frame[PROTO_HEADER_LEN + payload_len] and return full frame length. */
size_t proto_frame_seal(uint8_t *frame, uint16_t payload_len);

/* ZH: 单个物理链路的解析器；feed() 可以用任意分块调用。
 * EN: Parser for one physical link. feed() may be called with arbitrary chunks. */
void proto_parser_reset(proto_parser_t *p);
void proto_parser_feed(proto_parser_t *p, const uint8_t *data, size_t n, uint32_t now_ms);
/* ZH: 有完整且 CRC 有效的帧时填 *out 并返回 1。CRC 有效的未知 type 也返回，由调用方决定忽略。
 * EN: Returns 1 and fills *out when one complete, CRC-valid frame is available.
 *     Unknown types with a valid CRC are returned too; the caller decides to ignore them. */
int  proto_parser_next(proto_parser_t *p, proto_frame_t *out);
/* ZH: 超时后丢弃停滞的半截帧头（超时值由调用方给出）。
 * EN: Drop a stalled partial header after timeout (the caller chooses the timeout). */
int  proto_parser_expire(proto_parser_t *p, uint32_t now_ms, uint32_t timeout_ms);

/* ZH: (type,length,sid) 是否构成结构合法的线帧。
 * EN: True when (type,length,sid) is a structurally valid wire frame. */
int proto_length_ok(uint8_t type, uint16_t length, uint16_t sid, uint16_t data_len);

#ifdef __cplusplus
}
#endif
#endif /* L1_PROTO_H */
