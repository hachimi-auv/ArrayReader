#include "proto.h"
#include <string.h>

uint16_t proto_crc16(const uint8_t *data, size_t len)
{
    uint16_t crc = 0xFFFFu;
    size_t i;
    uint8_t b;
    for (i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (b = 0; b < 8u; ++b) {
            if (crc & 0x8000u) {
                crc = (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

size_t proto_frame_header(uint8_t *frame, uint8_t type, uint16_t payload_len,
                          uint16_t sid, uint32_t seq, uint32_t t_us)
{
    frame[0] = 0xA5u;
    frame[1] = 0x5Au;
    frame[2] = PROTO_MAJOR;
    frame[3] = type;
    proto_wr16(frame + 4, payload_len);
    proto_wr16(frame + 6, sid);
    proto_wr32(frame + 8, seq);
    proto_wr32(frame + 12, t_us);
    return PROTO_HEADER_LEN;
}

size_t proto_frame_seal(uint8_t *frame, uint16_t payload_len)
{
    size_t total = (size_t)PROTO_HEADER_LEN + (size_t)payload_len + (size_t)PROTO_CRC_LEN;
    uint16_t crc = proto_crc16(frame, (size_t)PROTO_HEADER_LEN + (size_t)payload_len);
    proto_wr16(frame + (size_t)PROTO_HEADER_LEN + (size_t)payload_len, crc);
    return total;
}

int proto_length_ok(uint8_t type, uint16_t length, uint16_t sid, uint16_t data_len)
{
    switch (type) {
    case PROTO_GET_INFO:
    case PROTO_STOP:
    case PROTO_PING:
    case PROTO_GET_STATUS:
    case PROTO_GET_TEMP:
        return length == 0u;
    case PROTO_START:
        return length == 12u;
    case PROTO_ACK:
        return length == 8u;
    case PROTO_STATUS:
        return length == 36u;
    case PROTO_INFO:
        return length >= 40u && length <= PROTO_MAX_PAYLOAD;
    case PROTO_DATA:
        if (sid == 0u || length == 0u || (length & 1u) != 0u) return 0;
        if (data_len != 0u && length != data_len) return 0;
        return 1;
    default:
        /* ZH: 未知 type：结构上只要求长度可被本解析器容纳，是否有效由 CRC 验证兜底。
         * EN: Unknown type: structurally only the parser capacity is required; CRC validation remains the gate. */
        return length <= PROTO_PARSER_CAP;
    }
}

void proto_parser_reset(proto_parser_t *p)
{
    memset(p, 0, sizeof(*p));
}

static void proto_parser_drop1(proto_parser_t *p)
{
    if (p->len > 0u) {
        memmove(p->buf, p->buf + 1, (size_t)p->len - 1u);
        p->len--;
    }
}

void proto_parser_feed(proto_parser_t *p, const uint8_t *data, size_t n, uint32_t now_ms)
{
    if (n == 0u) return;
    p->last_rx_ms = now_ms;
    while (n > 0u) {
        size_t space = (size_t)PROTO_PARSER_CAP - (size_t)p->len;
        if (space == 0u) {
            /* ZH: 缓冲区已满：丢弃最早一个字节并尝试重新同步。
             * EN: Buffer full: drop the earliest byte and try to resynchronise. */
            p->header_errors++;
            proto_parser_drop1(p);
            space = (size_t)PROTO_PARSER_CAP - (size_t)p->len;
        }
        size_t take = n < space ? n : space;
        memcpy(p->buf + p->len, data, take);
        p->len = (uint16_t)(p->len + take);
        data += take;
        n -= take;
    }
}

int proto_parser_next(proto_parser_t *p, proto_frame_t *out)
{
    for (;;) {
        uint16_t i = 0u;
        if (p->len < 2u) return 0;

        while (i + 1u < p->len) {
            if (p->buf[i] == 0xA5u && p->buf[i + 1u] == 0x5Au) break;
            i++;
        }
        if (i + 1u >= p->len) {
            /* ZH: 保留末尾的 0xA5：它可能是被拆开的魔数首字节。
             * EN: Preserve a trailing 0xA5: it may be the start of a split magic. */
            if (p->buf[p->len - 1u] == 0xA5u) {
                p->buf[0] = 0xA5u;
                p->len = 1u;
            } else {
                p->len = 0u;
            }
            return 0;
        }
        if (i != 0u) {
            memmove(p->buf, p->buf + i, (size_t)p->len - i);
            p->len = (uint16_t)(p->len - i);
        }
        if (p->len < PROTO_HEADER_LEN) return 0;

        uint8_t type = p->buf[3];
        uint16_t n = proto_rd16(p->buf + 4);
        uint16_t sid = proto_rd16(p->buf + 6);
        uint32_t seq = proto_rd32(p->buf + 8);
        uint32_t us = proto_rd32(p->buf + 12);

        if (p->buf[2] != PROTO_MAJOR ||
            !proto_length_ok(type, n, sid, p->data_len) ||
            (size_t)n + PROTO_HEADER_LEN + PROTO_CRC_LEN > (size_t)PROTO_PARSER_CAP) {
            p->header_errors++;
            proto_parser_drop1(p);
            continue;
        }

        size_t total = (size_t)PROTO_HEADER_LEN + (size_t)n + (size_t)PROTO_CRC_LEN;
        if (p->len < total) return 0;

        uint16_t got = proto_rd16(p->buf + total - 2u);
        uint16_t want = proto_crc16(p->buf, total - 2u);
        if (got != want) {
            p->crc_errors++;
            proto_parser_drop1(p);
            continue;
        }

        out->type = type;
        out->length = n;
        out->sid = sid;
        out->seq = seq;
        out->t_us = us;
        if (n != 0u) memcpy(out->payload, p->buf + PROTO_HEADER_LEN, n);
        if (n < (uint16_t)sizeof(out->payload)) {
            memset(out->payload + n, 0, sizeof(out->payload) - n);
        }
        p->frames++;
        memmove(p->buf, p->buf + total, (size_t)p->len - total);
        p->len = (uint16_t)((size_t)p->len - total);
        return 1;
    }
}

int proto_parser_expire(proto_parser_t *p, uint32_t now_ms, uint32_t timeout_ms)
{
    if (p->len == 0u) return 0;
    if ((uint32_t)(now_ms - p->last_rx_ms) < timeout_ms) return 0;
    p->expired++;
    proto_parser_drop1(p);
    p->last_rx_ms = now_ms;
    return p->len > 0u ? 1 : 0;
}
