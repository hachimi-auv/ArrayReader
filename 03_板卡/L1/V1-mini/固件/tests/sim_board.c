/* ZH: 主机驱动的 L1 V1-mini 固件核心模拟（与目标共用同一份核心 C 代码）。
 *     从 stdin 读简单命令；写出已发射帧（"TX role isdata len hex"）和事件。
 *     这是 TEST HARNESS，不是固件：身份和时钟均由命令显式给出。
 * EN: Host-driven simulation of the L1 V1-mini firmware core (same core C code as target).
 *     Reads simple commands from stdin; writes emitted frames ("TX role isdata len hex")
 *     and events. It is a TEST HARNESS, not firmware: identity and clock are explicit.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#include "proto.h"
#include "fw_core.h"

static fw_core_t g_core;
static proto_parser_t g_parser[3];
static uint32_t g_last_crc[3];
static uint32_t g_discard_value = 0u;
static int g_ready_to_quit = 0;

static int hexval(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
static int decode_hex(const char *s, uint8_t *out, int cap)
{
    int n = 0;
    while (*s) {
        int a = hexval((unsigned char)s[0]), b;
        if (a < 0) break;
        b = hexval((unsigned char)s[1]);
        if (b < 0 || n >= cap) return -1;
        out[n++] = (uint8_t)((a << 4) | b);
        s += 2;
    }
    return n;
}
static void print_hex(const uint8_t *p, uint16_t n)
{
    uint16_t i;
    for (i = 0; i < n; ++i) printf("%02X", p[i]);
}

static int sim_emit(void *ctx, uint8_t role, const uint8_t *frame, uint16_t len, uint8_t is_data)
{
    (void)ctx;
    printf("TX %u %u %u ", (unsigned)role, (unsigned)is_data, (unsigned)len);
    print_hex(frame, len);
    printf("\n");
    fflush(stdout);
    return 1;
}
static void sim_scan_start(void *ctx, uint8_t role, uint8_t mode, uint32_t ticks,
                           uint32_t actual, uint8_t single, uint16_t sid)
{
    (void)ctx;
    printf("EV SCAN_START role=%u mode=%u ticks=%u actual=%u single=%u sid=%u\n",
           role, mode, ticks, actual, single, sid);
    fflush(stdout);
}
static void sim_scan_stop(void *ctx, uint8_t reason)
{
    (void)ctx;
    printf("EV SCAN_STOP reason=%u\n", reason);
    fflush(stdout);
}
static uint32_t sim_discard_data(void *ctx, uint8_t role)
{
    uint32_t n = g_discard_value;
    (void)ctx;
    printf("EV DISCARD role=%u n=%u\n", role, n);
    fflush(stdout);
    g_discard_value = 0u;
    return n;
}

static void snap(void)
{
    fw_core_t *c = &g_core;
    uint8_t est = c->temp_status;
    if (est == PROTO_TEMP_VALID) {
        uint32_t age = (uint32_t)(c->now_us - c->temp_sample_us);
        if (age > FW_TEMP_STALE_US || age >= 0x80000000u) est = PROTO_TEMP_STALE;
    }
    printf("SNAP state=%u owner=%u sid=%u next_sid=%u mode=%u actual=%u ticks=%u single=%u fault=%u "
           "acquired=%u sent=%u drop_tx=%u invalid_frame=%u adc_overrun=%u rx_crc_error=%u "
           "temp_status=%u temp_eff=%u temp_centi=%d temp_us=%u now=%u\n",
           c->state, c->owner, c->sid, c->next_sid, c->mode, c->actual_mhz, c->frame_ticks,
           (unsigned)(c->state == FW_ST_SINGLE), c->fault, c->acquired, c->sent, c->drop_tx,
           c->invalid_frame, c->adc_overrun, c->rx_crc_error, c->temp_status, est,
           (int)c->temp_centi, c->temp_sample_us, c->now_us);
    fflush(stdout);
}

static void cmd_rx(int role, char *hex, uint32_t now)
{
    static uint8_t buf[4096];
    int n;
    proto_frame_t f;
    if (!hex || role < 1 || role > 2) { printf("ERR rx args\n"); return; }
    while (*hex == ' ') hex++;
    n = decode_hex(hex, buf, sizeof(buf));
    if (n < 0) { printf("ERR rx hex\n"); return; }
    proto_parser_feed(&g_parser[role], buf, (size_t)n, now / 1000u);
    for (;;) {
        if (!proto_parser_next(&g_parser[role], &f)) break;
        fw_core_handle_frame(&g_core, (uint8_t)role, &f, now);
    }
    if (g_parser[role].crc_errors != g_last_crc[role]) {
        fw_core_add_rx_crc_errors(&g_core, g_parser[role].crc_errors - g_last_crc[role]);
        g_last_crc[role] = g_parser[role].crc_errors;
    }
}

static void cmd_slot(char *arg)
{
    int valid = atoi(arg);
    char *p = strchr(arg, ' '); unsigned long frame_us; unsigned long now;
    static uint16_t codes[FW_L1_POINTS];
    int i, n;
    if (!p) { printf("ERR slot args\n"); return; }
    frame_us = strtoul(p + 1, &p, 10);
    now = strtoul(p + 1, &p, 10);
    if (valid) {
        static uint8_t raw[288];
        while (*p == ' ') p++;
        n = decode_hex(p, raw, sizeof(raw));
        if (n != 288) { printf("ERR slot payload %d\n", n); return; }
        for (i = 0; i < (int)FW_L1_POINTS; ++i) codes[i] = proto_rd16(raw + 2 * i);
        fw_core_slot(&g_core, codes, (uint32_t)frame_us, 1, (uint32_t)now);
    } else {
        fw_core_slot(&g_core, NULL, (uint32_t)frame_us, 0, (uint32_t)now);
    }
}

int main(void)
{
    char line[16384];
    setvbuf(stdout, NULL, _IOLBF, 0);
    memset(&g_core, 0, sizeof(g_core));
    printf("READY\n");
    fflush(stdout);

    while (fgets(line, sizeof(line), stdin)) {
        char *cmd = line, *p;
        size_t L = strlen(line);
        while (L && (line[L-1] == '\n' || line[L-1] == '\r')) line[--L] = '\0';
        p = cmd;
        while (*p && *p != ' ') p++;
        if (*p) *p++ = '\0';
        while (*p == ' ') p++;

        if (!strcmp(cmd, "INIT")) {
            unsigned long boot = strtoul(p, &p, 10);
            unsigned long first_sid = strtoul(p + 1, &p, 10);
            uint8_t uid[12];
            fw_core_config_t cfg; fw_core_hooks_t hooks;
            int n;
            while (*p == ' ') p++;
            n = decode_hex(p, uid, 12);
            if (n != 12) { printf("ERR init uid\n"); continue; }
            fw_core_config_default(&cfg);
            memcpy(cfg.uid, uid, 12);
            cfg.boot = (uint32_t)boot;
            cfg.first_sid = (uint16_t)first_sid;
            memset(&hooks, 0, sizeof(hooks));
            hooks.ctx = NULL;
            hooks.emit = sim_emit;
            hooks.scan_start = sim_scan_start;
            hooks.scan_stop = sim_scan_stop;
            hooks.discard_data = sim_discard_data;
            fw_core_init(&g_core, &cfg, &hooks);
            proto_parser_reset(&g_parser[1]); proto_parser_reset(&g_parser[2]);
            g_last_crc[1] = g_last_crc[2] = 0u;
            g_discard_value = 0u;
            printf("EV RESET boot=%u first_sid=%u\n", (unsigned)boot, (unsigned)first_sid);
        } else if (!strcmp(cmd, "RX")) {
            unsigned long role = strtoul(p, &p, 10);
            unsigned long now = strtoul(p + 1, &p, 10);
            cmd_rx((int)role, p + 1, (uint32_t)now);
        } else if (!strcmp(cmd, "SLOT")) {
            cmd_slot(p);
        } else if (!strcmp(cmd, "TEMP")) {
            unsigned long status = strtoul(p, &p, 10);
            int centi = (int)strtol(p + 1, &p, 10);
            unsigned long sample = strtoul(p + 1, &p, 10);
            fw_core_temp_update(&g_core, (uint8_t)status, (int16_t)centi, (uint32_t)sample);
        } else if (!strcmp(cmd, "TICK")) {
            uint32_t now = (uint32_t)strtoul(p, &p, 10);
            fw_core_tick(&g_core, now);
        } else if (!strcmp(cmd, "LINK")) {
            unsigned long role = strtoul(p, &p, 10);
            unsigned long up = strtoul(p + 1, &p, 10);
            unsigned long now = strtoul(p + 1, &p, 10);
            fw_core_link(&g_core, (uint8_t)role, (int)up, (uint32_t)now);
        } else if (!strcmp(cmd, "TXDONE")) {
            unsigned long isdata = strtoul(p, &p, 10);
            unsigned long cnt = strtoul(p + 1, &p, 10);
            while (cnt--) fw_core_tx_done(&g_core, (int)isdata);
        } else if (!strcmp(cmd, "DISCARD")) {
            g_discard_value = (uint32_t)strtoul(p, &p, 10);
        } else if (!strcmp(cmd, "READY")) {
            fw_core_set_ready(&g_core, atoi(p));
        } else if (!strcmp(cmd, "SNAP")) {
            snap();
        } else if (!strcmp(cmd, "QUIT")) {
            printf("BYE\n");
            g_ready_to_quit = 1;
            break;
        } else {
            printf("ERR unknown command '%s'\n", cmd);
        }
        printf("END\n");
        fflush(stdout);
    }
    (void)g_ready_to_quit;
    return 0;
}
