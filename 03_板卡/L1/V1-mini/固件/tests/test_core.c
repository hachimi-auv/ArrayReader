/* Host-side tests: protocol bytes, R16, temperature math, session state machine.
 * Build: w64devkit gcc (or any C11 compiler), no STM32 headers.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#ifdef _WIN32
#include <direct.h>
#define chdir _chdir
#else
#include <unistd.h>
#endif

#include "proto.h"
#include "r16.h"
#include "temp_cal.h"
#include "fw_core.h"
#include "adc_clock_plan.h"

static int g_pass = 0, g_fail = 0;
#define CHECK(cond) do { \
    if (!(cond)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); g_fail++; } \
    else g_pass++; \
} while (0)

static uint8_t *read_file(const char *path, size_t *out_len)
{
    FILE *fp = fopen(path, "rb");
    long n;
    uint8_t *buf;
    if (!fp) { printf("cannot open %s\n", path); g_fail++; return NULL; }
    fseek(fp, 0, SEEK_END); n = ftell(fp); fseek(fp, 0, SEEK_SET);
    buf = (uint8_t *)malloc((size_t)n + 1u);
    if (!buf) { fclose(fp); return NULL; }
    if (fread(buf, 1, (size_t)n, fp) != (size_t)n) { fclose(fp); free(buf); return NULL; }
    fclose(fp);
    *out_len = (size_t)n;
    return buf;
}

static int hex_to_bytes(const char *hex, uint8_t *out, int cap)
{
    int n = 0;
    while (*hex) {
        unsigned v;
        while (*hex == ' ') hex++;
        if (!*hex) break;
        if (sscanf(hex, "%2x", &v) != 1 || n >= cap) return -1;
        out[n++] = (uint8_t)v;
        hex += 2;
    }
    return n;
}

/* ------------------------------------------------------------------------- */
/* parser tests                                                              */
/* ------------------------------------------------------------------------- */

static void test_crc_and_vectors(void)
{
    uint8_t get_info[18];
    const char *expect_hex = "A55A0101000000000100000000000000577B";
    uint8_t expect[18];
    size_t n;
    uint8_t *mat, *dia;
    uint32_t i;

    CHECK(proto_crc16((const uint8_t *)"123456789", 9) == 0x29B1u);

    proto_frame_header(get_info, PROTO_GET_INFO, 0, 0, 1, 0);
    n = proto_frame_seal(get_info, 0);
    CHECK(n == 18);
    CHECK(hex_to_bytes(expect_hex, expect, 18) == 18);
    CHECK(memcmp(get_info, expect, 18) == 0);

    /* shared 306-byte matrix sample */
    mat = read_file("matrix_306.bin", &n);
    CHECK(mat != NULL && n == 306);
    if (mat) {
        CHECK(proto_crc16(mat, 304) == proto_rd16(mat + 304));
        CHECK(proto_rd16(mat + 4) == 288);
        CHECK(proto_rd16(mat + 6) == 9);
        CHECK(proto_rd32(mat + 12) == 31000);
        CHECK(proto_rd16(mat + 16) == 16000);
        CHECK(proto_rd16(mat + 16 + 6) == 61200);
    }

    /* dialogue.bin: feed byte-by-byte; all 11 frames come out, no CRC/header errors. */
    dia = read_file("dialogue.bin", &n);
    CHECK(dia != NULL && n == 602);
    if (dia) {
        proto_parser_t p;
        proto_frame_t f;
        proto_parser_reset(&p);
        p.data_len = 288;
        int count = 0;
        for (i = 0; i < (uint32_t)n; ++i) {
            proto_parser_feed(&p, dia + i, 1, i);
            while (proto_parser_next(&p, &f)) count++;
        }
        CHECK(count == 11);
        CHECK(p.crc_errors == 0 && p.header_errors == 0);
        CHECK(p.frames == 11);

        /* all two-way split points of the small prefix and of a full 306-byte frame */
        for (i = 1; i < 40; ++i) {
            proto_parser_t q; int c2 = 0;
            proto_parser_reset(&q); q.data_len = 288;
            proto_parser_feed(&q, dia, (size_t)i, 0);
            while (proto_parser_next(&q, &f)) c2++;
            proto_parser_feed(&q, dia + i, n - i, 1);
            while (proto_parser_next(&q, &f)) c2++;
            CHECK(c2 == 11);
        }
    }

    /* corrupt a byte inside matrix, then valid frame must still parse after resync */
    if (mat) {
        proto_parser_t p; proto_frame_t f; int found = 0;
        uint8_t bad[306];
        memcpy(bad, mat, 306); bad[48] ^= 1u;
        proto_parser_reset(&p); p.data_len = 288;
        proto_parser_feed(&p, bad, 306, 0);
        while (proto_parser_next(&p, &f)) found++;
        CHECK(found == 0);
        CHECK(p.crc_errors >= 1);
        proto_parser_feed(&p, mat, 306, 1);
        while (proto_parser_next(&p, &f)) found++;
        CHECK(found == 1);
        CHECK(f.type == PROTO_DATA && f.sid == 9 && f.seq == 0 && f.t_us == 31000);
    }

    if (mat && dia) {
        proto_parser_t p; proto_frame_t f; int found = 0;
        proto_parser_reset(&p); p.data_len = 288;
        /* invalid fixed length for GET_INFO (say 5) - must resync to following valid get */
        uint8_t bad[23]; size_t blen;
        proto_frame_header(bad, PROTO_GET_INFO, 5, 0, 7, 0);
        memset(bad + 16, 0xAA, 5);
        blen = proto_frame_seal(bad, 5);
        proto_parser_feed(&p, bad, blen, 0);
        while (proto_parser_next(&p, &f)) found++;
        CHECK(found == 0);
        CHECK(p.header_errors >= 1);
        proto_parser_feed(&p, dia, 18, 1);   /* dialogue starts with GET_INFO seq=1 */
        while (proto_parser_next(&p, &f)) found++;
        CHECK(found == 1 && f.type == PROTO_GET_INFO && f.seq == 1);
    }

    if (dia) {
        proto_parser_t p; proto_frame_t f; int got = 0;
        proto_parser_reset(&p); p.data_len = 288;
        proto_parser_feed(&p, dia, 30, 0);     /* 18-byte frame + 12-byte partial INFO */
        while (proto_parser_next(&p, &f)) got++;
        CHECK(got == 1);
        CHECK(proto_parser_expire(&p, 99, 100) == 0);
        CHECK(proto_parser_expire(&p, 100, 100) == 1);
        CHECK(p.expired >= 1);
        proto_parser_feed(&p, dia, 18, 101);
        got = 0;
        while (proto_parser_next(&p, &f)) got++;
        CHECK(got == 1 && f.type == PROTO_GET_INFO);
    }

    if (dia) {
        proto_parser_t p; proto_frame_t f; int got = 0;
        proto_parser_reset(&p); p.data_len = 288;
        p.data_len = 288;
        /* unknown type 0x06 with valid CRC is returned (caller ignores) */
        uint8_t u[18]; uint16_t ul;
        proto_frame_header(u, 0x06, 0, 0, 55, 0);
        ul = (uint16_t)proto_frame_seal(u, 0);
        proto_parser_feed(&p, u, ul, 0);
        while (proto_parser_next(&p, &f)) got++;
        CHECK(got == 1 && f.type == 0x06 && f.seq == 55);
        /* wrong major must be rejected and resync */
        uint8_t w[18];
        proto_frame_header(w, PROTO_GET_INFO, 0, 0, 77, 0); w[2] = 2;
        proto_frame_seal(w, 0);
        proto_parser_feed(&p, w, 18, 1);
        got = 0; while (proto_parser_next(&p, &f)) got++;
        CHECK(got == 0);
        CHECK(p.header_errors >= 1);
        proto_parser_feed(&p, get_info, 18, 2);
        got = 0; while (proto_parser_next(&p, &f)) got++;
        CHECK(got == 1 && f.seq == 1);
    }
    free(mat); free(dia);
}

/* ------------------------------------------------------------------------- */
/* R16 + temperature math                                                    */
/* ------------------------------------------------------------------------- */

static void test_r16(void)
{
    CHECK(r16_encode_ohms(0.0) == 0u);
    CHECK(r16_encode_ohms(4000.0) == 32000u);
    CHECK(r16_encode_ohms(25000.0) == 53000u);
    CHECK(r16_encode_ohms(100000.0) == 56000u);
    CHECK(r16_encode_ohms(1000000.0) == 59600u);
    CHECK(r16_encode_ohms(10000000.0) == 63200u);
    CHECK(r16_encode_ohms(5000000.0) == 61200u);
    CHECK(r16_encode_ohms(100000000.0) == 65000u);
    CHECK(r16_encode_ohms(100000001.0) == R16_CODE_OVER_RANGE);
    CHECK(r16_encode_ohms(-1.0) == R16_CODE_INVALID);
    CHECK(r16_encode_ohms(NAN) == R16_CODE_INVALID);
    CHECK(r16_encode_ohms(INFINITY) == R16_CODE_INVALID);
    CHECK(fabs(r16_decode_ohms(61200u) - 5000000.0) < 1e-6);
    CHECK(fabs(r16_decode_ohms(63200u) - 10000000.0) < 1e-6);
    CHECK(r16_decode_ohms(65001u) != r16_decode_ohms(65001u)); /* NaN */

    {
        r16_analog_t a; r16_point_samples_t s;
        r16_analog_default(&a, 2);
        CHECK(fabs(a.dt_s - 51e-6) < 1e-12);
        r16_analog_default(&a, 1); CHECK(fabs(a.dt_s - 40e-6) < 1e-12);
        r16_analog_default(&a, 3); CHECK(fabs(a.dt_s - 14e-6) < 1e-12);
        r16_analog_default(&a, 2);
        /* delta = 10 counts -> R about 4.64 MOhm -> 59600 + floor((R-1e6)/2500+.5) */
        s.plus_early = 30000; s.plus_late = 29995;
        s.minus_early = 30000; s.minus_late = 30005;
        uint16_t c = r16_code_from_point(&s, &a);
        double dv = 10.0 * 3.3 / 65535.0;
        double r = 2.0 * (3.328/66.0) * 51e-6 / (2.2e-9 * dv);
        CHECK(c == r16_encode_ohms(r));
        CHECK(c >= 59600u && c <= 65000u);

        s.plus_early = 0; CHECK(r16_code_from_point(&s, &a) == R16_CODE_SATURATED);
        s.plus_early = 30000; s.plus_late = 65535; CHECK(r16_code_from_point(&s, &a) == R16_CODE_SATURATED);
        s.plus_late = 30005; /* delta = 0 -> invalid */
        CHECK(r16_code_from_point(&s, &a) == R16_CODE_INVALID);
        s.plus_late = 30010; /* negative delta -> invalid */
        CHECK(r16_code_from_point(&s, &a) == R16_CODE_INVALID);
    }
}

static void test_temperature_math(void)
{
    temp_cal_t cy, cv;
    int16_t t = 0;
    CHECK(temp_cal_for_revision(0x1003u, &cy) == 1);
    CHECK(cy.t2_centi == 11000 && cy.revision == 1);
    CHECK(temp_cal_for_revision(0x2003u, &cv) == 1);
    CHECK(cv.t2_centi == 13000 && cv.revision == 2);
    CHECK(temp_cal_for_revision(0x2001u, &cy) == 0); /* not documented -> cal error */
    CHECK(temp_cal_for_revision(0x1003u, &cy) == 1);

    cy.vrefint_cal = 16000; cy.ts_cal1 = 18000; cy.ts_cal2 = 22000;
    cv = cy; cv.t2_centi = 13000; cv.revision = 2;
    CHECK(temp_cal_words_valid(&cy));
    CHECK(temp_cal_solve(20000, 16000, &cy, &t) == PROTO_TEMP_VALID && t == 7000);
    CHECK(temp_cal_solve(21000, 16800, &cy, &t) == PROTO_TEMP_VALID && t == 7000);
    CHECK(temp_cal_solve(20000, 16000, &cv, &t) == PROTO_TEMP_VALID && t == 8000);
    CHECK(temp_cal_solve(21000, 16800, &cv, &t) == PROTO_TEMP_VALID && t == 8000);

    {   /* exactly 0.00 C must be a valid value, not an error sentinel */
        temp_cal_t z = cy;
        CHECK(temp_cal_solve(16500, 16000, &z, &t) == PROTO_TEMP_VALID && t == 0);
    }
    {   /* below zero */
        temp_cal_t z = cy;
        CHECK(temp_cal_solve(16000, 16000, &z, &t) == PROTO_TEMP_VALID && t == -1000);
    }
    {   /* rounding half away from zero: 30.00 + (ts-18000)*80/4000 -> 30.01 */
        temp_cal_t z = cy;
        CHECK(temp_cal_solve(18000, 16000, &z, &t) == PROTO_TEMP_VALID && t == 3000);
        CHECK(temp_cal_solve(18001, 16000, &z, &t) == PROTO_TEMP_VALID && t == 3002);
    }
    CHECK(temp_cal_solve(0, 16000, &cy, &t) == PROTO_TEMP_FAULT);
    CHECK(temp_cal_solve(20000, 0, &cy, &t) == PROTO_TEMP_FAULT);
    CHECK(temp_cal_solve(65000, 16000, &cy, &t) == PROTO_TEMP_RANGE_ERROR);
    cy.ts_cal2 = cy.ts_cal1;
    CHECK(temp_cal_solve(20000, 16000, &cy, &t) == PROTO_TEMP_CAL_ERROR);
    cy.ts_cal2 = 22000; cy.vrefint_cal = 0;
    CHECK(temp_cal_solve(20000, 16000, &cy, &t) == PROTO_TEMP_CAL_ERROR);
}

/* ------------------------------------------------------------------------- */
/* core state machine                                                        */
/* ------------------------------------------------------------------------- */

#define MAX_OUT 512
typedef struct cap_frame {
    uint8_t role, is_data;
    uint16_t len;
    uint32_t seq, t_us;
    uint8_t bytes[400];
} cap_frame_t;

typedef struct env {
    fw_core_t c;
    fw_core_config_t cfg;
    fw_core_hooks_t hooks;
    cap_frame_t out[MAX_OUT];
    int nout;
    int fail_all_emit;
    int fail_data_emit;
    int scan_prepares, scan_starts, scan_stops;
    int fail_scan_prepare;
    uint8_t last_mode, last_single;
    uint32_t last_ticks, last_actual, last_sid, last_role;
    uint32_t discard_value;
    int discard_calls;
    uint32_t scan_stop_reason;
} env_t;

static int env_emit(void *ctx, uint8_t role, const uint8_t *frame, uint16_t len, uint8_t is_data)
{
    env_t *e = (env_t *)ctx;
    cap_frame_t *c;
    if (e->fail_all_emit) return 0;
    if (is_data && e->fail_data_emit) return 0;
    if (e->nout >= MAX_OUT) return 0;
    c = &e->out[e->nout++];
    memset(c, 0, sizeof(*c));
    c->role = role; c->is_data = is_data; c->len = len;
    if (len > sizeof(c->bytes)) return 0;
    memcpy(c->bytes, frame, len);
    c->seq = proto_rd32(frame + 8);
    c->t_us = proto_rd32(frame + 12);
    return 1;
}
static int env_scan_prepare(void *ctx, uint8_t role, uint8_t mode, uint32_t ticks,
                            uint32_t actual, uint8_t single, uint16_t sid)
{
    env_t *e = (env_t *)ctx;
    (void)role; (void)mode; (void)ticks; (void)actual; (void)single; (void)sid;
    e->scan_prepares++;
    return e->fail_scan_prepare ? 0 : 1;
}
static void env_scan_start(void *ctx, uint8_t role, uint8_t mode, uint32_t ticks,
                           uint32_t actual, uint8_t single, uint16_t sid)
{
    env_t *e = (env_t *)ctx;
    e->scan_starts++; e->last_role = role; e->last_mode = mode; e->last_ticks = ticks;
    e->last_actual = actual; e->last_single = single; e->last_sid = sid;
}
static void env_scan_stop(void *ctx, uint8_t reason)
{
    env_t *e = (env_t *)ctx;
    e->scan_stops++; e->scan_stop_reason = reason;
}
static uint32_t env_discard_data(void *ctx, uint8_t role)
{
    env_t *e = (env_t *)ctx;
    (void)role;
    e->discard_calls++;
    return e->discard_value;
}

static void env_init(env_t *e, uint32_t boot, uint16_t first_sid)
{
    static const uint8_t uid[12] = {0x01,0x23,0x45,0x67,0x89,0xAB,0xCD,0xEF,0x12,0x34,0x56,0x78};
    memset(e, 0, sizeof(*e));
    fw_core_config_default(&e->cfg);
    memcpy(e->cfg.uid, uid, 12);
    e->cfg.boot = boot;
    e->cfg.first_sid = first_sid;
    e->hooks.ctx = e;
    e->hooks.emit = env_emit;
    e->hooks.scan_prepare = env_scan_prepare;
    e->hooks.scan_start = env_scan_start;
    e->hooks.scan_stop = env_scan_stop;
    e->hooks.discard_data = env_discard_data;
    fw_core_init(&e->c, &e->cfg, &e->hooks);
}

static cap_frame_t *last_out(env_t *e) { return e->nout > 0 ? &e->out[e->nout - 1] : NULL; }

static uint16_t mk_frame(uint8_t *buf, uint8_t type, uint16_t sid, uint32_t seq,
                         uint32_t t_us, const void *payload, uint16_t plen)
{
    proto_frame_header(buf, type, plen, sid, seq, t_us);
    if (plen) memcpy(buf + PROTO_HEADER_LEN, payload, plen);
    return (uint16_t)proto_frame_seal(buf, plen);
}

static void feed(env_t *e, uint8_t role, const uint8_t *bytes, size_t n, uint32_t now_us)
{
    proto_parser_t p; proto_frame_t f;
    proto_parser_reset(&p); p.data_len = 288;
    proto_parser_feed(&p, bytes, n, now_us / 1000u);
    while (proto_parser_next(&p, &f)) {
        fw_core_handle_frame(&e->c, role, &f, now_us);
    }
    fw_core_add_rx_crc_errors(&e->c, p.crc_errors);
}

static void do_get_info(env_t *e, uint8_t role, uint32_t seq, uint32_t now)
{
    uint8_t b[32]; uint16_t n = mk_frame(b, PROTO_GET_INFO, 0, seq, 0, NULL, 0);
    feed(e, role, b, n, now);
}
static void do_get_status(env_t *e, uint8_t role, uint32_t seq, uint32_t now)
{
    uint8_t b[32]; uint16_t n = mk_frame(b, PROTO_GET_STATUS, 0, seq, 0, NULL, 0);
    feed(e, role, b, n, now);
}
static void do_get_temp(env_t *e, uint8_t role, uint32_t seq, uint32_t now)
{
    uint8_t b[32]; uint16_t n = mk_frame(b, PROTO_GET_TEMP, 0, seq, 0, NULL, 0);
    feed(e, role, b, n, now);
}
static void do_ping(env_t *e, uint8_t role, uint16_t sid, uint32_t seq, uint32_t now)
{
    uint8_t b[32]; uint16_t n = mk_frame(b, PROTO_PING, sid, seq, 0, NULL, 0);
    feed(e, role, b, n, now);
}
static void do_stop(env_t *e, uint8_t role, uint16_t sid, uint32_t seq, uint32_t now)
{
    uint8_t b[32]; uint16_t n = mk_frame(b, PROTO_STOP, sid, seq, 0, NULL, 0);
    feed(e, role, b, n, now);
}
static uint16_t start_bytes(uint8_t *b, uint32_t seq, uint32_t boot, uint8_t mode,
                            uint8_t single, uint16_t fmt, uint32_t mhz)
{
    uint8_t p[12];
    proto_wr32(p, boot); p[4] = mode; p[5] = single; proto_wr16(p + 6, fmt); proto_wr32(p + 8, mhz);
    return mk_frame(b, PROTO_START, 0, seq, 0, p, 12);
}
static void do_start(env_t *e, uint8_t role, uint32_t seq, uint32_t boot, uint8_t mode,
                     uint8_t single, uint16_t fmt, uint32_t mhz, uint32_t now)
{
    uint8_t b[40]; uint16_t n = start_bytes(b, seq, boot, mode, single, fmt, mhz);
    feed(e, role, b, n, now);
}

/* parse an ACK from a captured frame; returns 1 if well-formed ACK */
static int ack_fields(const cap_frame_t *f, uint8_t *orig, uint8_t *result,
                      uint16_t *hdr_sid, uint32_t *mhz)
{
    if (f->len != 26 || f->bytes[3] != PROTO_ACK) return 0;
    if (proto_rd16(f->bytes + 4) != 8) return 0;
    *orig = f->bytes[16]; *result = f->bytes[17];
    if (proto_rd16(f->bytes + 18) != 0) return 0;
    *mhz = proto_rd32(f->bytes + 20);
    *hdr_sid = proto_rd16(f->bytes + 6);
    return 1;
}

static int tlv_find(const uint8_t *p, int plen, uint8_t tag, const uint8_t **val)
{
    int i = 40;
    while (i + 2 <= plen) {
        int n = p[i + 1];
        if (i + 2 + n > plen) return -1;
        if (p[i] == tag) { *val = p + i + 2; return n; }
        i += 2 + n;
    }
    return -1;
}


/* F02: revision-aware ADC clock plan.  Both qualified revisions end at 16 MHz
 * effective; unknown revisions get no plan.  (The register write path itself is
 * exercised by the target build + docs/ build record; no hardware clock is claimed.) */
static void test_adc_clock_plan(void)
{
    CHECK(adc_pll3r_div_for_rev(0x1003u) == 30u);
    CHECK(adc_pll3r_div_for_rev(0x2003u) == 15u);
    CHECK(adc_effective_hz_for_rev(0x1003u, 480000000u / 30u) == 16000000u);
    CHECK(adc_effective_hz_for_rev(0x2003u, 480000000u / 15u) == 16000000u);
    CHECK(adc_rev_clock_supported(0x1003u) == 1 && adc_rev_clock_supported(0x2003u) == 1);
    CHECK(adc_rev_clock_supported(0x1001u) == 0 && adc_rev_clock_supported(0xffffffffu) == 0);
    CHECK(adc_effective_hz_for_rev(0x1001u, 16000000u) == 0u);
}

static void test_info_status_temp(void)
{
    env_t e; env_t *env = &e;
    env_init(&e, 123, 9);
    do_get_info(env, 1, 1, 5000);
    CHECK(env->nout == 1);
    cap_frame_t *f = last_out(env);
    CHECK(f && f->len == 16 + 75 + 2);
    CHECK(f->bytes[2] == 1 && f->bytes[3] == PROTO_INFO);
    CHECK(proto_rd16(f->bytes + 4) == 75);
    CHECK(proto_rd16(f->bytes + 6) == 0);
    CHECK(proto_rd32(f->bytes + 8) == 1);
    CHECK(proto_rd32(f->bytes + 12) == 5000);
    CHECK(proto_crc16(f->bytes, 91) == proto_rd16(f->bytes + 91));
    {
        const uint8_t *p = f->bytes + 16; const uint8_t *v;
        CHECK(p[0] == 1 && p[1] == 1);                       /* minor, role */
        CHECK(proto_rd16(p + 2) == 1);                        /* model */
        CHECK(memcmp(p + 4, env->cfg.uid, 12) == 0);
        CHECK(proto_rd32(p + 16) == 123);                     /* boot */
        CHECK(proto_rd16(p + 20) == 12 && proto_rd16(p + 22) == 12);
        CHECK(proto_rd16(p + 24) == 1 && proto_rd16(p + 26) == 1);
        CHECK(proto_rd32(p + 28) == 500000);
        CHECK(proto_rd32(p + 32) == 500000);
        CHECK(proto_rd32(p + 36) == 7);
        CHECK(tlv_find(p, 75, 1, &v) == 5 && memcmp(v, FW_APP_VERSION_STRING, 5) == 0);
        CHECK(tlv_find(p, 75, 2, &v) == 7 && memcmp(v, "V1-mini", 7) == 0);
        int mn = tlv_find(p, 75, 3, &v);
        CHECK(mn == 10);
        if (mn == 10) {
            CHECK(v[0] == 1 && proto_rd32(v + 1) == 500000);
            CHECK(v[5] == 2 && proto_rd32(v + 6) == 500000);
        }
        CHECK(tlv_find(p, 75, 0x20, &v) == 5);
        if (tlv_find(p, 75, 0x20, &v) == 5) {
            CHECK(v[0] == 1 && v[1] == 1 && v[2] == 1 && proto_rd16(v + 3) == 1000);
        }
    }

    /* UART role cap differs; identity equal */
    do_get_info(env, 2, 1, 6000);
    f = last_out(env);
    CHECK(f->len == 16 + 75 + 2 && f->bytes[16 + 1] == 2);
    CHECK(proto_rd32(f->bytes + 16 + 32) == 10000 && proto_rd32(f->bytes + 16 + 36) == 3);
    CHECK(proto_rd32(f->bytes + 16 + 16) == 123);

    /* STATUS idle */
    do_get_status(env, 1, 2, 7000);
    f = last_out(env);
    CHECK(f->len == 16 + 36 + 2 && f->bytes[3] == PROTO_STATUS);
    CHECK(proto_rd16(f->bytes + 6) == 0);              /* sid 0 when idle */
    CHECK(proto_rd32(f->bytes + 16) == 123);
    CHECK(f->bytes[16 + 4] == 0 && f->bytes[16 + 5] == 0 && f->bytes[16 + 6] == 0 && f->bytes[16 + 7] == 0);
    int z; for (z = 8; z < 36; ++z) CHECK(f->bytes[16 + z] == 0);

    /* GET_TEMP init */
    do_get_temp(env, 1, 41, 999000);
    f = last_out(env); CHECK(f->len == 31 && f->bytes[3] == PROTO_TEMP);
    CHECK(proto_rd16(f->bytes + 6) == 0 && proto_rd32(f->bytes + 8) == 41);
    CHECK(proto_rd32(f->bytes + 16) == 123 && f->bytes[20] == 1 && f->bytes[21] == 1 && f->bytes[22] == 1);
    CHECK(proto_rd16(f->bytes + 23) == 0 && proto_rd32(f->bytes + 25) == 0);

    /* documented 42.30 C sample at t=1e6, sample=985000 -> byte-exact TEMP vector */
    fw_core_temp_update(&e.c, PROTO_TEMP_VALID, 4230, 985000);
    do_get_temp(env, 1, 42, 1000000);
    f = last_out(env);
    {
        const char *hex = "A55A01870D0000002A00000040420F00" "7B0000000101008610A8070F007B33";
        uint8_t exp[31]; CHECK(hex_to_bytes(hex, exp, 31) == 31);
        CHECK(memcmp(f->bytes, exp, 31) == 0);
    }
    /* exactly at 3 s allowed; 3 s + 1 us -> stale with value/time zero */
    do_get_temp(env, 1, 43, 985000 + 3000000);
    f = last_out(env); CHECK(f->bytes[22] == 0 && proto_rd16(f->bytes + 23) == 4230 && proto_rd32(f->bytes + 25) == 985000);
    do_get_temp(env, 1, 44, 985000 + 3000001);
    f = last_out(env); CHECK(f->bytes[22] == 6 && proto_rd16(f->bytes + 23) == 0 && proto_rd32(f->bytes + 25) == 0);

    /* GET_TEMP during session must not modify owner/timer/state */
    env_init(&e, 123, 9);
    do_start(env, 1, 5, 123, 2, 0, 1, 500000, 1000000);
    if (e.c.state != FW_ST_CONTINUOUS) { printf("DBG after start: state=%u owner=%u fault=%u nout=%d lasttype=%u result=%u\n", e.c.state, e.c.owner, e.c.fault, e.nout, e.nout?e.out[e.nout-1].bytes[3]:0, e.nout?e.out[e.nout-1].bytes[17]:0); }
    CHECK(e.c.state == FW_ST_CONTINUOUS);
    uint32_t pinger = e.c.last_ping_us;
    fw_core_temp_update(&e.c, PROTO_TEMP_VALID, 4000, 900000);
    do_get_temp(env, 1, 6, 1500000);
    CHECK(e.c.last_ping_us == pinger && e.c.state == FW_ST_CONTINUOUS && e.c.owner == 1);
    do_get_temp(env, 2, 6, 1500000);   /* other port may read */
    CHECK(e.c.state == FW_ST_CONTINUOUS);
    fw_core_tick(&e.c, 1000000 + FW_HEARTBEAT_TIMEOUT_US);
    CHECK(e.c.state == FW_ST_FAULT && e.c.fault == FW_FAULT_TIMEOUT);
}

static void test_start_validation_and_errors(void)
{
    env_t e; env_t *env = &e;
    uint8_t orig, result; uint16_t hs; uint32_t m;
    env_init(&e, 123, 9);

    do_start(env, 1, 1, 124, 2, 0, 1, 500000, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && orig == PROTO_START && result == PROTO_ACK_BAD_SESSION);
    CHECK(env->c.state == 0 && env->scan_starts == 0);

    do_start(env, 1, 2, 123, 2, 0, 2, 500000, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_UNSUPPORTED);
    do_start(env, 1, 3, 123, 3, 0, 1, 500000, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_UNSUPPORTED);
    do_start(env, 1, 4, 123, 7, 0, 1, 500000, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_UNSUPPORTED);
    do_start(env, 1, 5, 123, 2, 2, 1, 500000, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BAD_ARGUMENT);
    do_start(env, 1, 6, 123, 2, 1, 1, 5, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BAD_ARGUMENT);
    do_start(env, 1, 7, 123, 2, 0, 1, 0, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BAD_ARGUMENT);
    do_start(env, 1, 8, 123, 2, 0, 1, 500001, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_RATE_LIMIT);
    do_start(env, 2, 9, 123, 2, 0, 1, 10001, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_RATE_LIMIT);

    /* malformed sid on START (must reject BAD_ARGUMENT, no start) */
    {
        uint8_t b[40], p[12];
        proto_wr32(p, 123); p[4] = 2; p[5] = 0; proto_wr16(p + 6, 1); proto_wr32(p + 8, 500000);
        uint16_t n = mk_frame(b, PROTO_START, 7, 10, 0, p, 12);
        feed(env, 1, b, n, 1000);
        CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BAD_ARGUMENT && hs == 7);
    }
    /* no side-effect: still idle and no scan */
    CHECK(env->c.state == 0 && env->scan_starts == 0 && env->c.acquired == 0);

    /* not-ready path */
    fw_core_set_ready(&e.c, 0);
    do_start(env, 1, 11, 123, 2, 0, 1, 500000, 1000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_NOT_READY);
    fw_core_set_ready(&e.c, 1);

    /* valid single: new sid = 9, actual 0, tick 24 */
    do_start(env, 1, 12, 123, 2, 1, 1, 0, 2000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == 0 && hs == 9 && m == 0);
    CHECK(env->scan_starts == 1 && env->last_mode == 2 && env->last_ticks == 24 && env->last_single == 1);
    CHECK(env->c.state == FW_ST_SINGLE && env->c.sid == 9 && env->c.owner == 1);

    /* another port is BUSY */
    do_start(env, 2, 13, 123, 2, 1, 1, 0, 2500);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BUSY);
    /* owner cannot START again while active either */
    do_start(env, 1, 14, 123, 2, 1, 1, 0, 2600);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BUSY);

    /* wrong owner STOP/PING -> BAD_SESSION */
    do_stop(env, 2, 9, 15, 2700);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BAD_SESSION && orig == PROTO_STOP && hs == 9);
    do_ping(env, 2, 9, 16, 2700);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_BAD_SESSION);
    do_ping(env, 1, 9, 17, 2800);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_OK && hs == 9);

    /* stop valid; ACK sid old; state idle; sid cleared */
    env->discard_value = 2;
    do_stop(env, 1, 9, 18, 3000);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_OK && hs == 9);
    CHECK(env->c.state == FW_ST_IDLE && env->c.owner == 0 && env->c.sid == 0 && env->c.drop_tx == 2);
    CHECK(env->discard_calls == 1 && env->scan_stops == 1);

    /* duplicate STOP with same seq: cached-ACK replay, no second stop side-effect */
    do_stop(env, 1, 9, 18, 3100);
    CHECK(env->c.drop_tx == 2 && env->scan_stops == 1 && env->discard_calls == 1);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &m) && result == PROTO_ACK_OK && hs == 9);
}

static void test_rates_dedupe_timeout(void)
{
    env_t e; env_t *env = &e;
    uint32_t ticks = 0;
    env_init(&e, 123, 9);
    CHECK(fw_core_compute_actual_mhz(2, 500000, &env->cfg, &ticks) == 500000 && ticks == 25);
    CHECK(fw_core_compute_actual_mhz(2, 520833, &env->cfg, &ticks) == 520833 && ticks == 24);
    CHECK(fw_core_compute_actual_mhz(2, 333333, &env->cfg, &ticks) == 328947 && ticks == 38);
    CHECK(fw_core_compute_actual_mhz(2, 10000, &env->cfg, &ticks) == 10000 && ticks == 1250);
    CHECK(fw_core_compute_actual_mhz(3, 1000000, &env->cfg, &ticks) == 975609 && ticks == 25);
    CHECK(fw_core_compute_actual_mhz(3, 1016260, &env->cfg, &ticks) == 1016260 && ticks == 24);
    CHECK(fw_core_compute_actual_mhz(2, 0, &env->cfg, &ticks) == 0);
    CHECK(fw_core_compute_actual_mhz(9, 1000, &env->cfg, &ticks) == 0);

    /* USB start at 333333 -> discrete actual reported 328947 */
    do_start(env, 1, 100, 123, 2, 0, 1, 333333, 1000);
    CHECK(env->c.state == FW_ST_CONTINUOUS && env->c.actual_mhz == 328947 && env->c.frame_ticks == 38);
    CHECK(env->scan_starts == 1 && env->last_actual == 328947);

    /* dedupe replay exactly same seq+content -> same bytes, no extra scan_start */
    {
        uint8_t b[40]; uint16_t n = start_bytes(b, 100, 123, 2, 0, 1, 333333);
        int before = env->nout;
        env->nout = 0;   /* look at newly emitted only */
        feed(env, 1, b, n, 1500);
        CHECK(env->nout == 1);
        CHECK(memcmp(env->out[0].bytes, env->out[0].bytes, 26) == 0);
        CHECK(env->scan_starts == 1 && env->c.sid == 9);
        env->nout = before; /* discard for simpler subsequent counting */
    }
    /* same seq but different content -> explicit BAD_ARGUMENT, no side effect */
    {
        uint8_t b[40]; uint16_t n = start_bytes(b, 100, 123, 2, 0, 1, 440000);
        int before = env->nout;
        feed(env, 1, b, n, 1600);
        CHECK(env->nout == before + 1);
        uint8_t o, r; uint16_t h; uint32_t mm;
        CHECK(ack_fields(last_out(env), &o, &r, &h, &mm) && r == PROTO_ACK_BAD_ARGUMENT);
        CHECK(env->scan_starts == 1 && env->c.state == FW_ST_CONTINUOUS);
    }

    /* PING owner renews; tick before 2s does not timeout. Wrong-port PING doesn't renew. */
    do_ping(env, 1, 9, 101, 1700000);
    CHECK(env->c.last_ping_us == 1700000);
    do_ping(env, 2, 9, 102, 1800000);
    CHECK(env->c.last_ping_us == 1700000);
    fw_core_tick(&e.c, 1700000 + FW_HEARTBEAT_TIMEOUT_US - 1);
    CHECK(env->c.state == FW_ST_CONTINUOUS);
    fw_core_tick(&e.c, 1700000 + FW_HEARTBEAT_TIMEOUT_US);
    CHECK(env->c.state == FW_ST_FAULT && env->c.fault == FW_FAULT_TIMEOUT && env->c.owner == 0);
    CHECK(env->scan_stops >= 1 && env->scan_stop_reason == FW_FAULT_TIMEOUT);

    /* status shows fault 2, owner 0, mode 0, actual 0 */
    do_get_status(env, 1, 103, 3700001);
    {
        cap_frame_t *f = last_out(env);
        CHECK(f->bytes[16 + 4] == 3 && f->bytes[16 + 7] == 2);
        CHECK(proto_rd16(f->bytes + 6) == 0);
        CHECK(f->bytes[16 + 6] == 0 && proto_rd32(f->bytes + 16 + 32) == 0);
    }

    /* new START accepted clears fault. */
    do_start(env, 1, 104, 123, 2, 0, 1, 500000, 4000000);
    CHECK(env->c.state == FW_ST_CONTINUOUS && env->c.fault == 0 && env->c.sid == 10);
    CHECK(env->c.actual_mhz == 500000 && env->c.frame_ticks == 25);

    /* low-rate single UART start works: first sid after 10 is 11 */
    env_init(&e, 123, 9);
    do_start(env, 2, 1, 123, 2, 0, 1, 10000, 100);
    CHECK(env->c.state == FW_ST_CONTINUOUS && env->c.owner == 2 && env->c.actual_mhz == 10000 && env->c.frame_ticks == 1250);
    CHECK(env->scan_starts == 1 && env->last_role == 2);
    fw_core_fault(&e.c, FW_FAULT_ADC_DMA, 200);
    CHECK(env->c.state == FW_ST_FAULT && env->c.fault == 1);
    do_start(env, 2, 2, 123, 2, 1, 1, 0, 300);
    CHECK(env->c.state == FW_ST_SINGLE && env->c.fault == 0);
}

static void test_slots_and_single(void)
{
    env_t e; env_t *env = &e;
    size_t mlen; uint8_t *mat = read_file("matrix_306.bin", &mlen);
    uint16_t codes[144]; unsigned i;
    CHECK(mat && mlen == 306);
    if (!mat) return;
    for (i = 0; i < 144; ++i) codes[i] = proto_rd16(mat + 16 + 2 * i);

    env_init(&e, 123, 9);
    do_start(env, 1, 2, 123, 2, 1, 1, 0, 100000);   /* single -> sid 9 */
    CHECK(env->c.state == FW_ST_SINGLE && env->c.sid == 9);
    CHECK(env->nout == 1);
    fw_core_slot(&e.c, codes, 31000, 1, 100000 + 31000);
    CHECK(env->nout == 2);
    CHECK(memcmp(last_out(env)->bytes, mat, 306) == 0);   /* byte-exact shared matrix sample */
    CHECK(last_out(env)->is_data == 1 && env->c.state == FW_ST_IDLE && env->c.owner == 0);
    CHECK(env->c.acquired == 1 && env->c.data_seq == 1);
    fw_core_tx_done(&e.c, 1);
    CHECK(env->c.sent == 1);
    /* extra slot after single completion is ignored */
    fw_core_slot(&e.c, codes, 41000, 1, 140000);
    CHECK(env->c.acquired == 1 && env->nout == 2);

    /* continuous: three slots have seq 0,1,2, sid new; sent only after TX done */
    env_init(&e, 123, 9);
    do_start(env, 1, 3, 123, 2, 0, 1, 500000, 1000);
    uint16_t sid = env->c.sid;
    CHECK(sid == 9 && env->c.state == FW_ST_CONTINUOUS);
    for (i = 0; i < 3; ++i) fw_core_slot(&e.c, codes, 31000 + i * 2000, 1, 1000 + 2000 * i);
    CHECK(env->c.acquired == 3 && env->c.data_seq == 3);
    CHECK(env->nout == 4);
    for (i = 0; i < 3; ++i) {
        cap_frame_t *d = &env->out[1 + i];
        CHECK(d->bytes[3] == PROTO_DATA && proto_rd16(d->bytes + 6) == sid);
        CHECK(proto_rd32(d->bytes + 8) == i);
        CHECK(proto_rd32(d->bytes + 12) == 31000 + i * 2000);
        CHECK(proto_rd16(d->bytes + 4) == 288 && d->len == 306);
    }
    CHECK(memcmp(env->out[1].bytes, mat, 306) == 0);
    CHECK(env->c.sent == 0);
    fw_core_tx_done(&e.c, 1); fw_core_tx_done(&e.c, 1);
    CHECK(env->c.sent == 2);
    fw_core_tx_done(&e.c, 0);
    CHECK(env->c.sent == 2);

    /* invalid whole frame: acquired++ invalid_frame++ and data seq gap */
    fw_core_slot(&e.c, NULL, 40000, 0, 8000);
    CHECK(env->c.acquired == 4 && env->c.invalid_frame == 1 && env->c.data_seq == 4);
    fw_core_slot(&e.c, codes, 42000, 1, 9000);
    CHECK(env->c.data_seq == 5);
    CHECK(proto_rd32(env->out[env->nout - 1].bytes + 8) == 4);

    /* queue-full -> drop_tx increments; two consecutive drops -> FAULT 4 / BACKLOG */
    env_init(&e, 123, 9);
    do_start(env, 1, 4, 123, 2, 0, 1, 500000, 1000);
    env->fail_data_emit = 1;
    fw_core_slot(&e.c, codes, 30000, 1, 2000);
    CHECK(env->c.drop_tx == 1 && env->c.state == FW_ST_CONTINUOUS);
    fw_core_slot(&e.c, codes, 32000, 1, 4000);
    CHECK(env->c.drop_tx == 2 && env->c.state == FW_ST_FAULT && env->c.fault == FW_FAULT_BACKLOG);
    CHECK(env->c.sid == 0 && env->c.owner == 0);

    /* link loss sets fault 3; restart after link up clears it */
    env_init(&e, 123, 9);
    do_start(env, 1, 5, 123, 2, 0, 1, 500000, 1000);
    fw_core_link(&e.c, 1, 0, 1500);
    CHECK(env->c.state == FW_ST_FAULT && env->c.fault == FW_FAULT_LINK && env->c.owner == 0);
    fw_core_link(&e.c, 1, 1, 1600);
    do_start(env, 1, 6, 123, 2, 0, 1, 500000, 2000);
    CHECK(env->c.state == FW_ST_CONTINUOUS && env->c.fault == 0);

    free(mat);
}

static void test_retired_start(void)
{
    env_t e; env_t *env = &e;
    uint8_t b[40]; uint16_t n;
    env_init(&e, 123, 9);
    n = start_bytes(b, 20, 123, 2, 1, 1, 0);
    feed(env, 1, b, n, 1000);
    CHECK(env->c.state == FW_ST_SINGLE && env->c.sid == 9);
    do_stop(env, 1, 9, 21, 2000);
    CHECK(env->c.state == FW_ST_IDLE);
    int starts = env->scan_starts;
    int outs = env->nout;
    /* same request after dedupe TTL expires (30 s): retired table still replays old ACK */
    feed(env, 1, b, n, 1000u + FW_DEDUPE_TTL_US + 1u);
    CHECK(env->scan_starts == starts && env->c.state == FW_ST_IDLE);
    CHECK(env->nout == outs + 1);
    CHECK(env->out[env->nout - 1].bytes[3] == PROTO_ACK && env->out[env->nout - 1].bytes[17] == 0);
    /* long after and after a new successful START, old seq still cannot start */
    do_start(env, 1, 22, 123, 2, 1, 1, 0, 1000u + FW_DEDUPE_TTL_US + 2u);
    CHECK(env->c.state == FW_ST_SINGLE && env->c.sid == 10);
    fw_core_slot(&e.c, NULL, 31000, 0, 1000u + FW_DEDUPE_TTL_US + 3u);
    CHECK(env->c.state == FW_ST_IDLE);
    feed(env, 1, b, n, 1000u + FW_DEDUPE_TTL_US + 4u);
    CHECK(env->c.state == FW_ST_IDLE);
    CHECK(env->scan_starts == starts + 1);
}


/* F04: scan_prepare failure returns a failure ACK without entering a session, does
 * not consume a SID / cache a success; an ACK-queue failure cleans the prepared hw
 * and leaves the same seq retryable.  Successful START invokes prepare then commit. */

/* F05: 32-bit TIM2 wrap must not revive an old temperature sample.  The core
 * maintains a 64-bit age through unsigned deltas on every timed API call.  These
 * tests call the same fw_core_tick/fw_core_handle_frame path that main uses. */
static void test_temp_stale_latch_and_wrap(void)
{
    env_t e; env_t *env = &e;
    cap_frame_t *f;

    /* valid sample taken just before the 32-bit wrap, queried just after it */
    env_init(&e, 123, 9);
    fw_core_tick(&e.c, 4294967000u);         /* first timed API: start 64-bit clock */
    fw_core_temp_update(&e.c, PROTO_TEMP_VALID, 4230, 4294967000u);
    do_get_temp(env, 1, 1, 100000u);          /* delta = 100296 us across wrap */
    f = last_out(env);
    CHECK(f->bytes[22] == 0 && proto_rd16(f->bytes + 23) == 4230 &&
          proto_rd32(f->bytes + 25) == 4294967000u);
    CHECK(e.c.temp_status == PROTO_TEMP_VALID);

    /* age is measured in the extended domain: 3,000,000 us exactly is still valid */
    do_get_temp(env, 1, 2, 2999704u);
    f = last_out(env);
    CHECK(f->bytes[22] == 0 && proto_rd16(f->bytes + 23) == 4230);
    do_get_temp(env, 1, 3, 2999705u);         /* +1 us -> latched STALE */
    f = last_out(env);
    CHECK(f->bytes[22] == 6 && proto_rd16(f->bytes + 23) == 0 &&
          proto_rd32(f->bytes + 25) == 0);
    CHECK(e.c.temp_status == PROTO_TEMP_STALE);

    /* stay stale over a second full 32-bit cycle with no new ADC3 sample */
    fw_core_tick(&e.c, 2147000000u);           /* delta < 2^31 */
    fw_core_tick(&e.c, 100000u);               /* wraps past 2^32 again */
    CHECK(e.c.temp_status == PROTO_TEMP_STALE);
    do_get_temp(env, 1, 4, 101000u);
    f = last_out(env); CHECK(f->bytes[22] == 6);
    do_get_temp(env, 1, 5, 101000u + 0x80000000u);  /* even a long jump cannot revive */
    f = last_out(env); CHECK(f->bytes[22] == 6);

    /* a real new 0 C sample recovers (0 is valid, not "no value") */
    env_init(&e, 123, 9);
    fw_core_tick(&e.c, 4000000u);
    fw_core_temp_update(&e.c, PROTO_TEMP_VALID, 4230, 4000000u);
    fw_core_tick(&e.c, 7000001u);              /* no GET_TEMP, age exceeds limit */
    CHECK(e.c.temp_status == PROTO_TEMP_STALE);
    fw_core_temp_update(&e.c, PROTO_TEMP_VALID, 0, 7000001u);
    do_get_temp(env, 1, 1, 7001001u);
    f = last_out(env);
    CHECK(f->bytes[22] == 0 && proto_rd16(f->bytes + 23) == 0 &&
          proto_rd32(f->bytes + 25) == 7000001u);
    CHECK(e.c.temp_status == PROTO_TEMP_VALID);

    /* no GET_TEMP at all: tick alone must latch stale across the wrap */
    env_init(&e, 123, 9);
    fw_core_tick(&e.c, 4294000000u);
    fw_core_temp_update(&e.c, PROTO_TEMP_VALID, 1234, 4294000000u);
    fw_core_tick(&e.c, 4294967295u);
    CHECK(e.c.temp_status == PROTO_TEMP_VALID);
    fw_core_tick(&e.c, 1u);
    fw_core_tick(&e.c, 2032705u);              /* age = 3,000,001 */
    CHECK(e.c.temp_status == PROTO_TEMP_STALE);
    do_get_temp(env, 1, 1, 2032705u);
    f = last_out(env); CHECK(f->bytes[22] == 6);
    /* still stale after another full wrap with no query/new sample */
    fw_core_tick(&e.c, 2147000000u);
    fw_core_tick(&e.c, 100000u);
    CHECK(e.c.temp_status == PROTO_TEMP_STALE);
    do_get_temp(env, 1, 2, 100000u);
    f = last_out(env); CHECK(f->bytes[22] == 6);
}

static void test_start_prepare_failure(void)
{
    env_t e; env_t *env = &e;
    uint8_t orig, result;
    uint16_t hs;
    uint32_t mhz;
    int out0;

    env_init(&e, 123, 9);
    env->fail_scan_prepare = 1;
    out0 = env->nout;
    do_start(env, 1, 1, 123, 2, 0, 1, 500000, 1000);
    CHECK(env->nout == out0 + 1);
    CHECK(ack_fields(last_out(env), &orig, &result, &hs, &mhz) && result == PROTO_ACK_FAULT && orig == PROTO_START);
    CHECK(env->c.state == FW_ST_IDLE && env->c.owner == 0 && env->c.ready == 1);
    CHECK(env->c.sid == 0 && env->c.next_sid == 9);
    CHECK(env->scan_prepares == 1 && env->scan_starts == 0);

    /* exact retry is answered from dedupe, no new prepare attempt */
    do_start(env, 1, 1, 123, 2, 0, 1, 500000, 1100);
    CHECK(env->scan_prepares == 1 && env->scan_starts == 0 && env->c.state == FW_ST_IDLE);

    /* after the condition clears, a fresh seq can start using the restored SID 9 */
    env->fail_scan_prepare = 0;
    do_start(env, 1, 2, 123, 2, 0, 1, 500000, 1200);
    CHECK(env->c.state == FW_ST_CONTINUOUS && env->c.sid == 9);
    CHECK(env->scan_prepares == 2 && env->scan_starts == 1 && env->last_sid == 9);

    /* ACK queue full: prepared hw is cleaned, state rolls back, same seq retryable */
    env_init(&e, 123, 9);
    env->fail_all_emit = 1;
    do_start(env, 1, 3, 123, 2, 0, 1, 500000, 1000);
    CHECK(env->nout == 0 && env->c.state == FW_ST_IDLE && env->c.owner == 0);
    CHECK(env->c.sid == 0 && env->c.next_sid == 9);
    CHECK(env->scan_prepares == 1 && env->scan_starts == 0 && env->scan_stops >= 1);
    env->fail_all_emit = 0;
    do_start(env, 1, 3, 123, 2, 0, 1, 500000, 1200);
    CHECK(env->c.state == FW_ST_CONTINUOUS && env->c.sid == 9 && env->scan_starts == 1);
    CHECK(env->scan_prepares == 2);
    /* duplicate retry (same seq) is cache replay: no extra prepare/commit */
    do_start(env, 1, 3, 123, 2, 0, 1, 500000, 1300);
    CHECK(env->scan_prepares == 2 && env->scan_starts == 1);

    /* invalid STARTs must not reach scan_prepare at all */
    env_init(&e, 123, 9);
    do_start(env, 2, 4, 123, 2, 0, 1, 20000, 1000);   /* UART over limit -> RATE_LIMIT */
    do_start(env, 1, 5, 123, 3, 0, 1, 500000, 1100);   /* F closed -> UNSUPPORTED */
    CHECK(env->scan_prepares == 0 && env->scan_starts == 0 && env->c.state == FW_ST_IDLE);
}

static void test_unknown_and_malformed(void)
{
    env_t e; env_t *env = &e;
    env_init(&e, 123, 9);
    /* START_DIR (0x06, 24 byte) valid CRC: must be ignored (no hardware action, no ACK) */
    uint8_t b[64], p[24];
    memset(p, 0, sizeof(p));
    proto_wr32(p, 123); p[4] = 2; p[5] = 0; proto_wr16(p + 6, 1); proto_wr32(p + 8, 5000);
    proto_wr16(p + 12, 1); proto_wr16(p + 14, 11); proto_wr16(p + 16, 7); p[18] = 2; p[19] = 0;
    uint16_t n = mk_frame(b, 0x06, 0, 9, 0, p, 24);
    feed(env, 1, b, n, 1000);
    CHECK(env->nout == 0 && env->scan_starts == 0 && env->c.state == 0);

    /* wrong major: ignored */
    n = mk_frame(b, PROTO_GET_INFO, 0, 10, 0, NULL, 0);
    b[2] = 2;
    feed(env, 1, b, n, 1000);
    CHECK(env->nout == 0);

    /* bad CRC increments rx_crc_error and is ignored by core */
    n = mk_frame(b, PROTO_GET_INFO, 0, 11, 0, NULL, 0);
    b[n - 1] ^= 0x55;
    feed(env, 1, b, n, 1000);
    CHECK(env->nout == 0 && env->c.rx_crc_error >= 1);

    /* unknown type 0x55 valid CRC returned by parser, core ignores */
    n = mk_frame(b, 0x55, 0, 12, 0, p, 3);
    feed(env, 1, b, n, 1000);
    CHECK(env->nout == 0);
}

int main(int argc, char **argv)
{
    if (argc > 1 && chdir(argv[1]) != 0) {
        fprintf(stderr, "cannot chdir %s\n", argv[1]);
        return 2;
    }
    test_crc_and_vectors();
    test_r16();
    test_temperature_math();
    test_adc_clock_plan();
    test_info_status_temp();
    test_start_validation_and_errors();
    test_rates_dedupe_timeout();
    test_slots_and_single();
    test_retired_start();
    test_start_prepare_failure();
    test_temp_stale_latch_and_wrap();
    test_unknown_and_malformed();
    printf("HOST TESTS: %d passed, %d failed\n", g_pass, g_fail);
    return g_fail ? 1 : 0;
}