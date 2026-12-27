#include "fw_core.h"
#include <string.h>

/* ------------------------------------------------------------------------- */
/* ZH: 小型辅助函数。 EN: small helpers. */
/* ------------------------------------------------------------------------- */

static uint32_t cfg_mode_limit(const fw_core_config_t *cfg, uint8_t role, uint8_t mode)
{
    if (mode < 1u || mode > 3u) return 0u;
    return (role == FW_CORE_ROLE_USB ? cfg->usb_mode_mhz[mode]
                                     : cfg->uart_mode_mhz[mode]);
}

void fw_core_config_default(fw_core_config_t *cfg)
{
    memset(cfg, 0, sizeof(*cfg));
    cfg->minor = FW_L1_PROTO_MINOR;
    strncpy(cfg->app_version, FW_APP_VERSION_STRING, sizeof(cfg->app_version) - 1u);
    strncpy(cfg->hw_revision, FW_HW_REVISION_STRING, sizeof(cfg->hw_revision) - 1u);
    cfg->max_acq_mhz = FW_MAX_ACQ_MHZ;
    cfg->max_port_usb_mhz = FW_USB_MAX_MHZ;
    cfg->max_port_uart_mhz = FW_UART_MAX_MHZ;
    cfg->caps_usb = FW_CAP_SINGLE | FW_CAP_CONTINUOUS | FW_CAP_HIGH_SPEED;
    cfg->caps_uart = FW_CAP_SINGLE | FW_CAP_CONTINUOUS;
    cfg->usb_mode_mhz[1] = FW_USB_MAX_MHZ;  /* ZH: B 调试档。 EN: B debug mode. */
    cfg->usb_mode_mhz[2] = FW_USB_MAX_MHZ;  /* ZH: P2 精测档。 EN: P2 precision mode. */
    cfg->usb_mode_mhz[3] = 0;               /* ZH: F 快档未实测，不公告。 EN: F fast mode is unmeasured and not announced. */
    cfg->uart_mode_mhz[1] = FW_UART_MAX_MHZ;
    cfg->uart_mode_mhz[2] = FW_UART_MAX_MHZ;
    cfg->uart_mode_mhz[3] = 0;
    cfg->mode_tick_us[1] = FW_L1_TICK_US_BP2;
    cfg->mode_tick_us[2] = FW_L1_TICK_US_BP2;
    cfg->mode_tick_us[3] = FW_L1_TICK_US_F;
    cfg->temp_period_ms = PROTO_TEMP_PERIOD_MS;
    cfg->temp_source_id = PROTO_TEMP_SOURCE_MCU;
    cfg->temp_kind = PROTO_TEMP_KIND_MCU;
}

uint32_t fw_core_compute_actual_mhz(uint8_t mode, uint32_t requested_mhz,
                                    const fw_core_config_t *cfg, uint32_t *out_ticks)
{
    uint64_t tick, denom, n, actual;
    if (cfg == NULL || requested_mhz == 0u || mode < 1u || mode > 3u) return 0;
    tick = cfg->mode_tick_us[mode];
    if (tick == 0u) return 0;
    denom = (uint64_t)requested_mhz * tick;
    if (denom == 0u) return 0;
    n = 1000000000ull / denom;                    /* ZH: 候选 tick 数。 EN: candidate tick count. */
    if (n < FW_L1_TICKS_PER_FRAME) n = FW_L1_TICKS_PER_FRAME;
    if (n > 0xFFFFFFFFull) return 0;
    actual = 1000000000ull / (n * tick);          /* ZH: 向下取整到 mHz。 EN: floor to mHz. */
    if (actual > requested_mhz) {                 /* ZH: 绝不快于请求。 EN: never faster than requested. */
        n++;
        actual = 1000000000ull / (n * tick);
    }
    if (actual == 0u || actual > 0xFFFFFFFFull) return 0;
    if (out_ticks) *out_ticks = (uint32_t)n;
    return (uint32_t)actual;
}

void fw_core_init(fw_core_t *c, const fw_core_config_t *cfg, const fw_core_hooks_t *hooks)
{
    memset(c, 0, sizeof(*c));
    if (cfg) c->cfg = *cfg;
    if (hooks) c->hooks = *hooks;
    c->state = FW_ST_IDLE;
    c->next_sid = (c->cfg.first_sid == 0u) ? 1u : c->cfg.first_sid;
    c->ready = 1u;
    c->temp_status = PROTO_TEMP_INIT;
    c->retired_next = 0u;
}

void fw_core_set_ready(fw_core_t *c, int ready) { c->ready = ready ? 1u : 0u; }
void fw_core_add_rx_crc_errors(fw_core_t *c, uint32_t n) { c->rx_crc_error += n; }
void fw_core_add_drop_tx(fw_core_t *c, uint32_t n) { c->drop_tx += n; }
void fw_core_tx_done(fw_core_t *c, int is_data) { if (is_data) c->sent++; }

/* ------------------------------------------------------------------------- */
/* ZH: 去重缓存 + 已接受 START 的重试退休表。 EN: dedupe cache + retired accepted START replies. */
/* ------------------------------------------------------------------------- */

static int dedupe_same(const fw_dedupe_entry_t *e, const proto_frame_t *f)
{
    uint16_t n = f->length <= 12u ? f->length : 0u;
    return e->req_type == f->type && e->req_len == f->length &&
           e->req_sid == f->sid && memcmp(e->req_payload, f->payload, n) == 0;
}

/* ZH: 返回0=无，1=重放(out)，2=同 seq 但内容不同。 EN: returns 0 none, 1 replay (out), 2 same seq different content. */
static int dedupe_lookup(fw_core_t *c, uint8_t role, const proto_frame_t *f,
                         fw_dedupe_entry_t **out)
{
    unsigned i;
    *out = NULL;
    for (i = 0; i < FW_DEDUPE_MAX; ++i) {
        fw_dedupe_entry_t *e = &c->dedupe[i];
        uint32_t age;
        if (!e->valid) continue;
        age = (uint32_t)(c->now_us - e->at_us);
        if (age >= FW_DEDUPE_TTL_US) { e->valid = 0u; continue; }
        if (e->role != role || e->seq != f->seq) continue;
        if (dedupe_same(e, f)) { *out = e; return 1; }
        return 2;
    }
    return 0;
}

static void dedupe_put(fw_core_t *c, uint8_t role, const proto_frame_t *req,
                       const uint8_t *reply, uint16_t reply_len)
{
    unsigned i, pick = 0u;
    uint32_t oldest_age = 0u;
    int found = 0;
    if (reply_len > FW_REPLY_MAX) return;
    for (i = 0; i < FW_DEDUPE_MAX; ++i) {
        fw_dedupe_entry_t *e = &c->dedupe[i];
        if (!e->valid) { pick = i; found = 1; break; }
        if (e->role == role && e->seq == req->seq) { pick = i; found = 2; break; }
    }
    if (found == 0) {
        for (i = 0; i < FW_DEDUPE_MAX; ++i) {
            fw_dedupe_entry_t *e = &c->dedupe[i];
            uint32_t age = (uint32_t)(c->now_us - e->at_us);
            if (age >= FW_DEDUPE_TTL_US) { pick = i; found = 2; break; }
            if (age > oldest_age) { oldest_age = age; pick = i; }
        }
    }
    {
        fw_dedupe_entry_t *e = &c->dedupe[pick];
        memset(e, 0, sizeof(*e));
        e->valid = 1u;
        e->role = role;
        e->req_type = req->type;
        e->req_len = req->length;
        e->req_sid = req->sid;
        e->seq = req->seq;
        memcpy(e->req_payload, req->payload, req->length <= 12u ? req->length : 0u);
        e->at_us = c->now_us;
        e->reply_len = reply_len;
        memcpy(e->reply, reply, reply_len);
    }
}

static fw_retired_entry_t *retired_find(fw_core_t *c, uint8_t role, const proto_frame_t *f)
{
    unsigned i;
    for (i = 0; i < FW_RETIRED_MAX; ++i) {
        fw_retired_entry_t *e = &c->retired[i];
        if (e->valid && e->role == role && e->seq == f->seq) return e;
    }
    return NULL;
}

static void retired_put(fw_core_t *c, uint8_t role, const proto_frame_t *req,
                        const uint8_t *reply, uint16_t reply_len)
{
    fw_retired_entry_t *e;
    unsigned i;
    if (reply_len > FW_REPLY_MAX) return;
    for (i = 0; i < FW_RETIRED_MAX; ++i) {
        if (c->retired[i].valid && c->retired[i].role == role &&
            c->retired[i].seq == req->seq) { e = &c->retired[i]; break; }
    }
    if (i == FW_RETIRED_MAX) {
        e = &c->retired[c->retired_next % FW_RETIRED_MAX];
        c->retired_next = (uint16_t)((c->retired_next + 1u) % FW_RETIRED_MAX);
    }
    memset(e, 0, sizeof(*e));
    e->valid = 1u; e->role = role; e->seq = req->seq; e->req_len = req->length;
    memcpy(e->req_payload, req->payload, req->length <= 12u ? req->length : 0u);
    e->reply_len = reply_len;
    memcpy(e->reply, reply, reply_len);
}

static int retired_same(const fw_retired_entry_t *e, const proto_frame_t *f)
{
    return e->req_len == f->length && memcmp(e->req_payload, f->payload, f->length) == 0;
}

static void clear_role_caches(fw_core_t *c, uint8_t role)
{
    unsigned i;
    for (i = 0; i < FW_DEDUPE_MAX; ++i)
        if (c->dedupe[i].role == role) c->dedupe[i].valid = 0u;
    for (i = 0; i < FW_RETIRED_MAX; ++i)
        if (c->retired[i].role == role) c->retired[i].valid = 0u;
}

/* ------------------------------------------------------------------------- */
/* ZH: 帧构造与发射。 EN: frame construction and emission. */
/* ------------------------------------------------------------------------- */

static int fw_emit(fw_core_t *c, uint8_t role, const uint8_t *frame, uint16_t len, uint8_t is_data)
{
    if (c->hooks.emit == NULL) return 0;
    return c->hooks.emit(c->hooks.ctx, role, frame, len, is_data) ? 1 : 0;
}

static uint16_t build_info_payload(const fw_core_t *c, uint8_t role, uint8_t *p)
{
    uint16_t n = 40u;
    size_t vl;
    unsigned m;
    uint32_t caps, maxport;
    uint16_t mlen = 0u, i;

    p[0] = c->cfg.minor;
    p[1] = role;
    proto_wr16(p + 2, FW_L1_MODEL);
    memcpy(p + 4, c->cfg.uid, 12u);
    proto_wr32(p + 16, c->cfg.boot);
    proto_wr16(p + 20, FW_L1_ROWS);
    proto_wr16(p + 22, FW_L1_COLS);
    proto_wr16(p + 24, FW_L1_FMT);
    proto_wr16(p + 26, FW_L1_MAP_ID);
    proto_wr32(p + 28, c->cfg.max_acq_mhz);
    maxport = (role == FW_CORE_ROLE_USB) ? c->cfg.max_port_usb_mhz : c->cfg.max_port_uart_mhz;
    caps = (role == FW_CORE_ROLE_USB) ? c->cfg.caps_usb : c->cfg.caps_uart;
    proto_wr32(p + 32, maxport);
    proto_wr32(p + 36, caps);

    /* ZH: TLV 1：应用 SemVer UTF-8。 EN: TLV 1: application SemVer UTF-8. */
    vl = strlen(c->cfg.app_version);
    if (vl > 64u) vl = 64u;
    p[n++] = PROTO_TLV_VERSION; p[n++] = (uint8_t)vl;
    memcpy(p + n, c->cfg.app_version, vl); n = (uint16_t)(n + vl);
    /* ZH: TLV 2：硬件修订 UTF-8。 EN: TLV 2: hardware revision UTF-8. */
    vl = strlen(c->cfg.hw_revision);
    if (vl > 64u) vl = 64u;
    p[n++] = PROTO_TLV_HARDWARE; p[n++] = (uint8_t)vl;
    memcpy(p + n, c->cfg.hw_revision, vl); n = (uint16_t)(n + vl);
    /* ZH: TLV 3：模式表，每模式 <BI>（仅公告的模式）。 EN: TLV 3: mode table <BI> per mode (only announced modes). */
    for (m = 1; m <= 3; ++m) {
        uint32_t lim = (role == FW_CORE_ROLE_USB) ? c->cfg.usb_mode_mhz[m] : c->cfg.uart_mode_mhz[m];
        if (lim != 0u) mlen = (uint16_t)(mlen + 5u);
    }
    p[n++] = PROTO_TLV_MODES; p[n++] = (uint8_t)mlen;
    i = n;
    for (m = 1; m <= 3; ++m) {
        uint32_t lim = (role == FW_CORE_ROLE_USB) ? c->cfg.usb_mode_mhz[m] : c->cfg.uart_mode_mhz[m];
        if (lim == 0u) continue;
        p[i++] = (uint8_t)m;
        proto_wr32(p + i, lim); i = (uint16_t)(i + 4u);
    }
    n = i;
    /* ZH: TLV 0x20 温度描述：值域 ver=1 后接 <BBH> id/kind/period。 EN: TLV 0x20 temperature descriptor: ver=1 then <BBH> id/kind/period. */
    p[n++] = PROTO_TLV_TEMP; p[n++] = 5u; p[n++] = 1u;
    p[n++] = c->cfg.temp_source_id; p[n++] = c->cfg.temp_kind;
    proto_wr16(p + n, c->cfg.temp_period_ms); n = (uint16_t)(n + 2u);
    return n;
}

static uint16_t build_status_payload(const fw_core_t *c, uint8_t *p)
{
    uint8_t active = (c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE) ? 1u : 0u;
    proto_wr32(p + 0, c->cfg.boot);
    p[4] = c->state;
    p[5] = c->owner;
    p[6] = active ? c->mode : 0u;
    p[7] = c->fault;
    proto_wr32(p + 8, c->acquired);
    proto_wr32(p + 12, c->sent);
    proto_wr32(p + 16, c->drop_tx);
    proto_wr32(p + 20, c->invalid_frame);
    proto_wr32(p + 24, c->adc_overrun);
    proto_wr32(p + 28, c->rx_crc_error);
    proto_wr32(p + 32, c->state == FW_ST_CONTINUOUS ? c->actual_mhz : 0u);
    return 36u;
}

static uint16_t build_temp_payload(fw_core_t *c, uint8_t *p)
{
    uint8_t st = c->temp_status;   /* ZH: 已由 fw_core_advance_clock 老化/锁存。 EN: already aged/latched by fw_core_advance_clock. */
    int16_t val = 0;
    uint32_t smp = 0u;
    if (st == PROTO_TEMP_VALID) {
        val = c->temp_centi;
        smp = c->temp_sample_us;
    }
    proto_wr32(p + 0, c->cfg.boot);
    p[4] = 1u;                          /* ZH: 温度源计数。 EN: count. */
    p[5] = c->cfg.temp_source_id;
    p[6] = st;
    proto_wr16(p + 7, (uint16_t)val);   /* ZH: 有符号二进制补码。 EN: signed two's complement. */
    proto_wr32(p + 9, smp);
    return 13u;
}

/* ------------------------------------------------------------------------- */
/* ZH: F05：扩展单调温度时钟 / 过期锁存。 EN: F05: extended monotonic temperature clock / stale latch. */
/* ------------------------------------------------------------------------- */
static void fw_core_temp_age_check(fw_core_t *c)
{
    uint64_t age;
    if (c->temp_status != PROTO_TEMP_VALID || !c->clock_started) return;
    if (c->clock_us64 < c->temp_sample_us64) {
        c->temp_sample_us64 = c->clock_us64;
        return;
    }
    age = c->clock_us64 - c->temp_sample_us64;
    if (age > (uint64_t)FW_TEMP_STALE_US) {
        /* ZH: 锁存 STALE，直到收到真正新的有效样本（fw_core_temp_update）。
         * EN: Latch STALE until a real new valid sample arrives (fw_core_temp_update). */
        c->temp_status = PROTO_TEMP_STALE;
        c->temp_centi = 0;
        c->temp_sample_us = 0u;
        c->temp_sample_us64 = 0u;
    }
}

/* ZH: 每个带 now_us 的公开 API 都用 uint32 无符号差推进 64 位域。正常 TIM2 回绕只是一个正的小
 *     delta，因此扩展时钟继续前进，旧样本的年龄不会回缩（针对 F05 的计时回绕）。
 * EN: Every public API carrying now_us advances a 64-bit domain through unsigned 32-bit
 *     differences. A normal TIM2 wrap is a small positive delta, so the extended clock
 *     keeps growing and the old sample age cannot shrink back. */
static void fw_core_advance_clock(fw_core_t *c, uint32_t now_us)
{
    if (!c->clock_started) {
        c->clock_started = 1u;
        c->clock_us64 = (uint64_t)now_us;
        c->clock_last_us = now_us;
        return;
    }
    {
        uint32_t d = now_us - c->clock_last_us;
        if (d < 0x80000000u) {
            c->clock_us64 += (uint64_t)d;
            c->clock_last_us = now_us;
        }
        /* ZH: 否则是倒退或乱序时间戳（仅测试）：忽略，不回拨。
         * EN: else: backwards/out-of-order timestamp (tests only): ignore, do not rewind. */
    }
    fw_core_temp_age_check(c);
}

/* ZH: 用载荷字节构造并发射应答帧；被接受则写入去重缓存。
 * EN: Build and emit a reply frame from payload bytes. Caches when accepted. */
static int send_reply(fw_core_t *c, uint8_t role, const proto_frame_t *req,
                      uint8_t type, uint16_t sid, uint16_t t_us_mode,
                      const uint8_t *payload, uint16_t plen, int cache)
{
    uint8_t frame[PROTO_HEADER_LEN + PROTO_PARSER_CAP + PROTO_CRC_LEN];
    uint16_t len, total;
    (void)t_us_mode;
    if (plen > PROTO_PARSER_CAP - PROTO_HEADER_LEN - PROTO_CRC_LEN) return 0;
    proto_frame_header(frame, type, plen, sid, req->seq, c->now_us);
    if (plen) memcpy(frame + PROTO_HEADER_LEN, payload, plen);
    total = (uint16_t)proto_frame_seal(frame, plen);
    len = (uint16_t)(PROTO_HEADER_LEN + plen + PROTO_CRC_LEN);
    (void)len;
    if (!fw_emit(c, role, frame, total, 0u)) return 0;
    if (cache) dedupe_put(c, role, req, frame, total);
    return 1;
}

static int send_ack(fw_core_t *c, uint8_t role, const proto_frame_t *req,
                    uint8_t result, uint32_t actual, uint16_t header_sid, int cache)
{
    uint8_t p[8];
    p[0] = req->type; p[1] = result; p[2] = 0u; p[3] = 0u;
    proto_wr32(p + 4, actual);
    return send_reply(c, role, req, PROTO_ACK, header_sid, 0u, p, 8u, cache);
}

/* ------------------------------------------------------------------------- */
/* ZH: 协议处理函数。 EN: handlers. */
/* ------------------------------------------------------------------------- */

static void handle_get_info(fw_core_t *c, uint8_t role, const proto_frame_t *f)
{
    uint8_t payload[PROTO_PARSER_CAP];
    uint16_t n;
    if (f->sid != 0u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }
    n = build_info_payload(c, role, payload);
    send_reply(c, role, f, PROTO_INFO, 0u, 0u, payload, n, 1);
}

static void handle_get_status(fw_core_t *c, uint8_t role, const proto_frame_t *f)
{
    uint8_t payload[36];
    uint16_t sid;
    if (f->sid != 0u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }
    build_status_payload(c, payload);
    sid = (c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE) ? c->sid : 0u;
    send_reply(c, role, f, PROTO_STATUS, sid, 0u, payload, 36u, 1);
}

static void handle_get_temp(fw_core_t *c, uint8_t role, const proto_frame_t *f)
{
    uint8_t payload[13];
    if (f->sid != 0u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }
    build_temp_payload(c, payload);
    send_reply(c, role, f, PROTO_TEMP, 0u, 0u, payload, 13u, 1);
}

static void handle_ping(fw_core_t *c, uint8_t role, const proto_frame_t *f)
{
    int active = (c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE);
    if (active && c->owner == role && c->sid == f->sid && f->sid != 0u) {
        c->last_ping_us = c->now_us;
        send_ack(c, role, f, PROTO_ACK_OK, 0u, f->sid, 1);
    } else {
        send_ack(c, role, f, PROTO_ACK_BAD_SESSION, 0u, f->sid, 1);
    }
}

static uint16_t alloc_sid(fw_core_t *c)
{
    uint16_t s = c->next_sid;
    if (s == 0u) s = 1u;
    c->next_sid = (s == 0xFFFFu) ? 1u : (uint16_t)(s + 1u);
    c->sid = s;
    return s;
}

static void handle_stop(fw_core_t *c, uint8_t role, const proto_frame_t *f)
{
    int active = (c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE);
    if (!(active && c->owner == role && c->sid == f->sid && f->sid != 0u)) {
        send_ack(c, role, f, PROTO_ACK_BAD_SESSION, 0u, f->sid, 1);
        return;
    }
    /* ZH: 完成安全停机后再 ACK：停触发 -> 交还 PB15 高 -> 清行/极性 -> 丢弃旧 sid 未发数据。
     * EN: ACK only after safe stop: stop triggers -> PB15 back high -> clear rows/polarity -> drop old-sid queued DATA. */
    c->state = FW_ST_STOPPING;
    if (c->hooks.scan_stop) c->hooks.scan_stop(c->hooks.ctx, 0u);
    if (c->hooks.discard_data) c->drop_tx += c->hooks.discard_data(c->hooks.ctx, role);
    c->owner = 0u;
    c->mode = 0u;
    c->requested_mhz = 0u;
    c->actual_mhz = 0u;
    c->frame_ticks = 0u;
    c->state = FW_ST_IDLE;
    c->consecutive_drops = 0u;
    /* ZH: fault 保留最近一次停机原因，直到下一次成功 START。
     * EN: fault retains the last stop reason until the next successful START. */
    send_ack(c, role, f, PROTO_ACK_OK, 0u, f->sid, 1);
    c->sid = 0u;
}

static void handle_start(fw_core_t *c, uint8_t role, const proto_frame_t *f)
{
    uint32_t boot, mhz, mode_limit, allowed, actual = 0u, ticks = 0u;
    uint8_t mode, flags, single;
    uint16_t fmt, new_sid;
    uint32_t caps;
    uint8_t old_state, old_fault;
    uint16_t old_sid, old_next;
    uint8_t old_owner, old_mode;
    uint32_t old_req, old_actual, old_ticks, old_ping, old_dseq, old_drops;
    uint8_t p[8];

    if (f->length != 12u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }
    if (f->sid != 0u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }

    boot = proto_rd32(f->payload + 0);
    mode = f->payload[4];
    flags = f->payload[5];
    fmt = proto_rd16(f->payload + 6);
    mhz = proto_rd32(f->payload + 8);

    if (boot != c->cfg.boot) { send_ack(c, role, f, PROTO_ACK_BAD_SESSION, 0u, f->sid, 1); return; }
    if (c->owner != 0u) { send_ack(c, role, f, PROTO_ACK_BUSY, 0u, f->sid, 1); return; }
    if (!c->ready) { send_ack(c, role, f, PROTO_ACK_NOT_READY, 0u, f->sid, 1); return; }
    if (fmt != FW_L1_FMT) { send_ack(c, role, f, PROTO_ACK_UNSUPPORTED, 0u, f->sid, 1); return; }
    if (mode < 1u || mode > 3u) { send_ack(c, role, f, PROTO_ACK_UNSUPPORTED, 0u, f->sid, 1); return; }
    mode_limit = cfg_mode_limit(&c->cfg, role, mode);
    if (mode_limit == 0u) { send_ack(c, role, f, PROTO_ACK_UNSUPPORTED, 0u, f->sid, 1); return; }
    if ((flags & (uint8_t)~1u) != 0u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }

    caps = (role == FW_CORE_ROLE_USB) ? c->cfg.caps_usb : c->cfg.caps_uart;
    single = (uint8_t)(flags & 1u);
    if (single) {
        if (mhz != 0u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }
        if ((caps & FW_CAP_SINGLE) == 0u) { send_ack(c, role, f, PROTO_ACK_UNSUPPORTED, 0u, f->sid, 1); return; }
        ticks = FW_L1_TICKS_PER_FRAME;
        actual = 0u;
    } else {
        if (mhz == 0u) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 1); return; }
        if ((caps & FW_CAP_CONTINUOUS) == 0u) { send_ack(c, role, f, PROTO_ACK_UNSUPPORTED, 0u, f->sid, 1); return; }
        allowed = mode_limit;
        if (allowed > c->cfg.max_acq_mhz) allowed = c->cfg.max_acq_mhz;
        if (role == FW_CORE_ROLE_USB && allowed > c->cfg.max_port_usb_mhz) allowed = c->cfg.max_port_usb_mhz;
        if (role == FW_CORE_ROLE_UART && allowed > c->cfg.max_port_uart_mhz) allowed = c->cfg.max_port_uart_mhz;
        if (mhz > allowed) { send_ack(c, role, f, PROTO_ACK_RATE_LIMIT, 0u, f->sid, 1); return; }
        actual = fw_core_compute_actual_mhz(mode, mhz, &c->cfg, &ticks);
        if (actual == 0u) { send_ack(c, role, f, PROTO_ACK_RATE_LIMIT, 0u, f->sid, 1); return; }
    }

    /* ZH: 保存足够状态，以便 ACK 无法入队时回滚（没有 ACK 绝不启动）。
     * EN: Save enough state to roll back if the ACK cannot be queued (never start without ACK). */
    old_state = c->state; old_fault = c->fault; old_sid = c->sid; old_next = c->next_sid;
    old_owner = c->owner; old_mode = c->mode; old_req = c->requested_mhz; old_actual = c->actual_mhz;
    old_ticks = c->frame_ticks; old_ping = c->last_ping_us; old_dseq = c->data_seq; old_drops = c->consecutive_drops;

    new_sid = alloc_sid(c);

    /* ZH: F04：在成功 ACK 入队前准备硬件。scan_prepare 只配置/武装（不开定时器触发）；
     *     它可返回0，此时只答 FAULT，从不进入活动会话。主机测试可不提供该 hook。
     * EN: F04: prepare hardware BEFORE the success ACK is queued. scan_prepare only
     *     configures/arms (no timer triggers); it can return 0 and we answer FAULT
     *     without ever entering an active session. The hook is optional for host tests. */
    if (c->hooks.scan_prepare &&
        !c->hooks.scan_prepare(c->hooks.ctx, role, mode, ticks, actual, single, new_sid)) {
        c->next_sid = old_next;
        c->sid = old_sid;
        send_ack(c, role, f, PROTO_ACK_FAULT, 0u, f->sid, 1);
        return;
    }

    c->state = single ? FW_ST_SINGLE : FW_ST_CONTINUOUS;
    c->owner = role;
    c->mode = mode;
    c->requested_mhz = mhz;
    c->actual_mhz = actual;
    c->frame_ticks = ticks;
    c->fault = FW_FAULT_NONE;
    c->last_ping_us = c->now_us;
    c->session_us = c->now_us;
    c->data_seq = 0u;
    c->consecutive_drops = 0u;

    p[0] = PROTO_START; p[1] = PROTO_ACK_OK; p[2] = 0u; p[3] = 0u;
    proto_wr32(p + 4, actual);

    {
        uint8_t frame[PROTO_HEADER_LEN + 8u + PROTO_CRC_LEN];
        uint16_t total;
        proto_frame_header(frame, PROTO_ACK, 8u, new_sid, f->seq, c->now_us);
        memcpy(frame + PROTO_HEADER_LEN, p, 8u);
        total = (uint16_t)proto_frame_seal(frame, 8u);
        if (!fw_emit(c, role, frame, total, 0u)) {
            /* ZH: ACK 未入队：释放已准备的硬件（仍无触发）。
             * EN: ACK not queued: release the prepared hardware (still no triggers). */
            if (c->hooks.scan_stop) c->hooks.scan_stop(c->hooks.ctx, 0u);
            /* ZH: 回滚；主机可用同 seq 重试，该成功应答未被缓存。
             * EN: Roll back; the host can retry the same seq and it is not cached as accepted. */
            c->state = old_state; c->fault = old_fault; c->sid = old_sid; c->next_sid = old_next;
            c->owner = old_owner; c->mode = old_mode; c->requested_mhz = old_req;
            c->actual_mhz = old_actual; c->frame_ticks = old_ticks; c->last_ping_us = old_ping;
            c->data_seq = old_dseq; c->consecutive_drops = old_drops;
            return;
        }
        dedupe_put(c, role, f, frame, total);
        retired_put(c, role, f, frame, total);
    }

    /* ZH: F04：ACK 已入队、会话已接受。提交动作打开预选的首 tick 和定时器触发。之后的任何
     *     失败必须走 fw_core_fault（释放 owner、state=FAULT、scan_stop -> PB15 高/无行驱动）。
     * EN: F04: the ACK is queued and the session is accepted. Commit starts the preselected
     *     first tick and timer triggers. Any later failure must go through fw_core_fault
     *     (owner released, state=FAULT, scan_stop -> PB15 high/no rows). */
    if (c->hooks.scan_start) {
        c->hooks.scan_start(c->hooks.ctx, role, mode, ticks, actual, single, new_sid);
    }
}

void fw_core_handle_frame(fw_core_t *c, uint8_t role, const proto_frame_t *f, uint32_t now_us)
{
    fw_dedupe_entry_t *hit = NULL;
    int dl;
    if (c == NULL || f == NULL) return;
    fw_core_advance_clock(c, now_us);
    c->now_us = now_us;
    if (role != FW_CORE_ROLE_USB && role != FW_CORE_ROLE_UART) return;

    switch (f->type) {
    case PROTO_GET_INFO: case PROTO_START: case PROTO_STOP: case PROTO_PING:
    case PROTO_GET_STATUS: case PROTO_GET_TEMP:
        break;
    default:
        return;   /* ZH: 未知 type 或板->主机 type：CRC 有效也忽略。 EN: unknown type or a board->host type: ignore after valid CRC. */
    }

    dl = dedupe_lookup(c, role, f, &hit);
    if (dl == 1) { fw_emit(c, role, hit->reply, hit->reply_len, 0u); return; }
    if (dl == 2) { send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 0); return; }

    if (f->type == PROTO_START) {
        fw_retired_entry_t *re = retired_find(c, role, f);
        if (re != NULL) {
            if (retired_same(re, f)) { fw_emit(c, role, re->reply, re->reply_len, 0u); return; }
            send_ack(c, role, f, PROTO_ACK_BAD_ARGUMENT, 0u, f->sid, 0);
            return;
        }
    }

    switch (f->type) {
    case PROTO_GET_INFO:   handle_get_info(c, role, f); break;
    case PROTO_GET_STATUS: handle_get_status(c, role, f); break;
    case PROTO_GET_TEMP:   handle_get_temp(c, role, f); break;
    case PROTO_PING:       handle_ping(c, role, f); break;
    case PROTO_STOP:       handle_stop(c, role, f); break;
    case PROTO_START:      handle_start(c, role, f); break;
    default: break;
    }
}

/* ------------------------------------------------------------------------- */
/* ZH: 定时器、链路与故障。 EN: timers / link / faults. */
/* ------------------------------------------------------------------------- */

void fw_core_fault(fw_core_t *c, uint8_t fault, uint32_t now_us)
{
    fw_core_advance_clock(c, now_us);
    c->now_us = now_us;
    if (c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE) {
        uint8_t owner = c->owner;
        c->state = FW_ST_STOPPING;
        if (c->hooks.scan_stop) c->hooks.scan_stop(c->hooks.ctx, fault);
        if (c->hooks.discard_data) c->drop_tx += c->hooks.discard_data(c->hooks.ctx, owner);
        c->owner = 0u;
        c->sid = 0u;
        c->mode = 0u;
        c->requested_mhz = 0u;
        c->actual_mhz = 0u;
        c->frame_ticks = 0u;
        c->consecutive_drops = 0u;
        c->state = FW_ST_FAULT;
        c->fault = fault;
    } else {
        if (fault != 0u) { c->fault = fault; c->state = FW_ST_FAULT; }
    }
}

void fw_core_tick(fw_core_t *c, uint32_t now_us)
{
    fw_core_advance_clock(c, now_us);
    c->now_us = now_us;
    if (c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE) {
        if ((uint32_t)(now_us - c->last_ping_us) >= FW_HEARTBEAT_TIMEOUT_US) {
            fw_core_fault(c, FW_FAULT_TIMEOUT, now_us);
        }
    }
}

void fw_core_link(fw_core_t *c, uint8_t role, int up, uint32_t now_us)
{
    fw_core_advance_clock(c, now_us);
    c->now_us = now_us;
    if (role != FW_CORE_ROLE_USB && role != FW_CORE_ROLE_UART) return;
    if (!up) {
        if ((c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE) && c->owner == role) {
            fw_core_fault(c, FW_FAULT_LINK, now_us);
        }
        clear_role_caches(c, role);
    }
}

void fw_core_slot(fw_core_t *c, const uint16_t *codes, uint32_t frame_us,
                  int valid, uint32_t now_us)
{
    uint32_t seq;
    uint32_t sid;
    uint8_t owner;
    fw_core_advance_clock(c, now_us);
    c->now_us = now_us;
    if (c->state != FW_ST_CONTINUOUS && c->state != FW_ST_SINGLE) return;

    owner = c->owner;
    sid = c->sid;
    seq = c->data_seq;
    c->data_seq++;
    c->acquired++;

    if (!valid || codes == NULL) {
        c->invalid_frame++;
    } else {
        uint8_t frame[PROTO_L1_DATA_FRAME_LEN];
        unsigned i;
        for (i = 0; i < FW_L1_POINTS; ++i) proto_wr16(frame + PROTO_HEADER_LEN + 2u * i, codes[i]);
        proto_frame_header(frame, PROTO_DATA, PROTO_L1_DATA_PAYLOAD, (uint16_t)sid, seq, frame_us);
        (void)proto_frame_seal(frame, PROTO_L1_DATA_PAYLOAD);
        if (fw_emit(c, owner, frame, PROTO_L1_DATA_FRAME_LEN, 1u)) {
            c->consecutive_drops = 0u;
        } else {
            c->drop_tx++;
            c->consecutive_drops++;
        }
    }

    if (c->state == FW_ST_SINGLE) {
        if (c->hooks.scan_stop) c->hooks.scan_stop(c->hooks.ctx, 0u);
        c->state = FW_ST_IDLE;
        c->owner = 0u;
        c->sid = 0u;
        c->mode = 0u;
        c->requested_mhz = 0u;
        c->actual_mhz = 0u;
        c->frame_ticks = 0u;
        c->consecutive_drops = 0u;
        return;
    }
    if (c->consecutive_drops >= FW_OVERLOAD_STREAK) {
        fw_core_fault(c, FW_FAULT_BACKLOG, now_us);
    }
}

void fw_core_temp_update(fw_core_t *c, uint8_t status, int16_t centi, uint32_t sample_us)
{
    if (status == PROTO_TEMP_VALID) {
        int32_t diff;
        c->temp_status = PROTO_TEMP_VALID;
        c->temp_centi = centi;
        c->temp_sample_us = sample_us;
        if (!c->clock_started) {
            c->clock_started = 1u;
            c->clock_us64 = (uint64_t)sample_us;
            c->clock_last_us = sample_us;
            c->temp_sample_us64 = c->clock_us64;
            return;
        }
        diff = (int32_t)(sample_us - c->clock_last_us);
        if (diff > 0 && diff < 1000000) {
            /* ZH: 采样时间戳略早于上一轮主循环 tick 的时钟位置：推进时钟。
             * EN: sample timestamp is slightly ahead of the last loop tick: advance the clock. */
            c->clock_us64 += (uint32_t)diff;
            c->clock_last_us = sample_us;
            c->temp_sample_us64 = c->clock_us64;
        } else {
            int64_t s64 = (int64_t)c->clock_us64 + (int64_t)diff;
            if (s64 < 0) s64 = 0;
            c->temp_sample_us64 = (uint64_t)s64;
            if (c->temp_sample_us64 > c->clock_us64) c->temp_sample_us64 = c->clock_us64;
        }
        fw_core_temp_age_check(c);
    } else {
        if (status < PROTO_TEMP_INIT || status > PROTO_TEMP_STALE) status = PROTO_TEMP_FAULT;
        c->temp_status = status;
        c->temp_centi = 0;
        c->temp_sample_us = 0u;
        c->temp_sample_us64 = 0u;
    }
}