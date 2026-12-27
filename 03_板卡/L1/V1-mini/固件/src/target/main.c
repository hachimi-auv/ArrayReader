/* ZH: L1 V1-mini STM32H743VIT6 应用入口。
 *     上电流程：最早把 PB15 置高 / PE 行清低 / PD8 低 -> 时钟 -> 时基与 GPIO ->
 *     ADC1/TIM1/DMA 扫描自检 -> ADC3 温度初始化 -> USART1 + USB CDC -> core 会话。
 *     一切扫描都只能由合法 START 通过 fw_core 的 scan_prepare(准备) + scan_start(提交) hook 启动。
 * EN: L1 V1-mini STM32H743VIT6 application entry.
 *     Boot order: earliest PB15 high / PE rows low / PD8 low -> clocks -> timebase and GPIO ->
 *     ADC1/TIM1/DMA scan self-test -> ADC3 temperature init -> USART1 + USB CDC -> core session.
 *     Scanning may start only from a valid START through fw_core's scan_prepare (arm) + scan_start (commit) hooks. */
#include "stm32h7xx_hal.h"
#include "board_pins.h"
#include "timebase.h"
#include "clock.h"
#include "scan.h"
#include "temp_service.h"
#include "serial.h"
#include "usb_app.h"
#include "fw_core.h"
#include "proto.h"
#include "fw_version.h"
#include <string.h>

fw_core_t g_core;

/* ------------------------------------------------------------------------- */
/* ZH: 每端口 TX 队列：控制帧严格优先于 DATA。 EN: TX queues: control frames get strict priority over DATA, both per port. */
/* ------------------------------------------------------------------------- */
#define TX_CTRL_SLOTS 8u
#define TX_DATA_SLOTS 16u
#define TX_FRAME_MAX  320u

typedef struct tx_frame_slot { uint16_t len; uint8_t data[TX_FRAME_MAX]; } tx_frame_slot_t;
typedef struct tx_queue {
    tx_frame_slot_t ctrl[TX_CTRL_SLOTS]; uint16_t chead, ccount;
    tx_frame_slot_t data[TX_DATA_SLOTS]; uint16_t dhead, dcount;
} tx_queue_t;

static tx_queue_t g_txq[3];
static uint8_t  g_tx_inflight[3];       /* ZH: 0 无，1 控制，2 数据。 EN: 0 none, 1 control, 2 data. */
static uint8_t  g_tx_buf[3][TX_FRAME_MAX];
static uint16_t g_tx_len[3];
static uint8_t  g_usb_ready_prev;

static void txq_reset(uint8_t role)
{
    g_txq[role].chead = 0u; g_txq[role].ccount = 0u;
    g_txq[role].dhead = 0u; g_txq[role].dcount = 0u;
}

static int txq_push(uint8_t role, const uint8_t *frame, uint16_t len, int is_data)
{
    tx_queue_t *q = &g_txq[role];
    tx_frame_slot_t *s;
    if (role != 1u && role != 2u) return 0;
    if (len > TX_FRAME_MAX) return 0;
    if (is_data) {
        if (q->dcount >= TX_DATA_SLOTS) return 0;
        s = &q->data[(q->dhead + q->dcount) % TX_DATA_SLOTS];
        q->dcount++;
    } else {
        if (q->ccount >= TX_CTRL_SLOTS) return 0;
        s = &q->ctrl[(q->chead + q->ccount) % TX_CTRL_SLOTS];
        q->ccount++;
    }
    s->len = len;
    memcpy(s->data, frame, len);
    return 1;
}

static int hook_emit(void *ctx, uint8_t role, const uint8_t *frame, uint16_t len, uint8_t is_data)
{
    (void)ctx;
    return txq_push(role, frame, len, is_data ? 1 : 0);
}

static int hook_scan_prepare(void *ctx, uint8_t role, uint8_t mode, uint32_t frame_ticks,
                             uint32_t actual_mhz, uint8_t single, uint16_t sid)
{
    (void)ctx; (void)role; (void)actual_mhz;
    return scan_prepare(mode, frame_ticks, single, sid);
}

static void hook_scan_start(void *ctx, uint8_t role, uint8_t mode, uint32_t frame_ticks,
                            uint32_t actual_mhz, uint8_t single, uint16_t sid)
{
    (void)ctx; (void)role; (void)mode; (void)frame_ticks; (void)actual_mhz; (void)single; (void)sid;
    scan_commit();
}

static void hook_scan_stop(void *ctx, uint8_t reason)
{
    (void)ctx; (void)reason;
    scan_disarm();
}

static uint32_t hook_discard_data(void *ctx, uint8_t role)
{
    uint32_t n;
    (void)ctx;
    if (role != 1u && role != 2u) return 0u;
    n = g_txq[role].dcount;
    g_txq[role].dcount = 0u;
    g_txq[role].dhead = 0u;
    return n;
}

/* ZH: 由主循环调用：完成回调后发下一帧（控制先于数据）。
 * EN: Called from main loop. Fires completion -> next frame (ctrl before data). */
static void tx_service(void)
{
    uint8_t role;
    for (role = 1u; role <= 2u; ++role) {
        int done;
        tx_queue_t *q = &g_txq[role];
        if (g_tx_inflight[role]) {
            done = (role == 1u) ? usb_app_tx_take_done() : uart1_tx_take_done();
            if (!done) continue;
            if (g_tx_inflight[role] == 2u) fw_core_tx_done(&g_core, 1);
            g_tx_inflight[role] = 0u;
        }
        if (g_tx_inflight[role] == 0u) {
            tx_frame_slot_t *s = 0;
            uint8_t kind = 0u;
            int ok = 0;
            if (q->ccount) { s = &q->ctrl[q->chead]; kind = 1u; }
            else if (q->dcount) { s = &q->data[q->dhead]; kind = 2u; }
            if (!s) continue;
            if (s->len > TX_FRAME_MAX) { /* ZH: 不应发生。 EN: impossible. */ continue; }
            memcpy(g_tx_buf[role], s->data, s->len);
            g_tx_len[role] = s->len;
            if (role == 1u) {
                if (usb_app_link_ready()) ok = usb_app_tx_start(g_tx_buf[role], s->len);
            } else {
                if (!uart1_tx_busy()) ok = uart1_tx_start(g_tx_buf[role], s->len);
            }
            if (ok) {
                g_tx_inflight[role] = kind;
                if (kind == 1u) {
                    q->chead = (uint16_t)((q->chead + 1u) % TX_CTRL_SLOTS); q->ccount--;
                } else {
                    q->dhead = (uint16_t)((q->dhead + 1u) % TX_DATA_SLOTS); q->dcount--;
                }
            }
        }
    }
}

/* ------------------------------------------------------------------------- */
/* ZH: 每端口协议解析器。 EN: per-port protocol parser. */
/* ------------------------------------------------------------------------- */
static proto_parser_t g_parser[3];
static uint32_t g_crc_seen[3];

static void parser_reset_role(uint8_t role)
{
    proto_parser_reset(&g_parser[role]);
    g_parser[role].data_len = (uint16_t)PROTO_L1_DATA_PAYLOAD;
    g_crc_seen[role] = 0u;
}

static void parser_report_crc(uint8_t role)
{
    uint32_t cur = g_parser[role].crc_errors;
    if (cur != g_crc_seen[role]) {
        fw_core_add_rx_crc_errors(&g_core, cur - g_crc_seen[role]);
        g_crc_seen[role] = cur;
    }
}

static void parser_run(uint8_t role, uint32_t now_us)
{
    proto_frame_t f;
    for (;;) {
        if (!proto_parser_next(&g_parser[role], &f)) break;
        fw_core_handle_frame(&g_core, role, &f, now_us);
    }
    parser_report_crc(role);
    if (proto_parser_expire(&g_parser[role], now_us / 1000u, 100u)) {
        for (;;) {
            if (!proto_parser_next(&g_parser[role], &f)) break;
            fw_core_handle_frame(&g_core, role, &f, now_us);
        }
        parser_report_crc(role);
    }
}

static void drain_rx(uint32_t now_us)
{
    uint8_t chunk[64];
    unsigned n = 0u;
    uint8_t b;

    while (n < sizeof(chunk) && usb_app_read_byte(&b)) chunk[n++] = b;
    if (n) proto_parser_feed(&g_parser[1], chunk, n, now_us / 1000u);
    parser_run(1u, now_us);

    n = 0u;
    while (n < sizeof(chunk) && uart1_read_byte(&b)) chunk[n++] = b;
    if (n) proto_parser_feed(&g_parser[2], chunk, n, now_us / 1000u);
    parser_run(2u, now_us);
}

/* ------------------------------------------------------------------------- */
/* ZH: USB 链路状态：已配置且未挂起/复位。 EN: USB link state (configured and not suspended/reset). */
/* ------------------------------------------------------------------------- */
static void usb_link_update(uint32_t now_us)
{
    int ready = usb_app_link_ready();
    if ((uint8_t)ready == g_usb_ready_prev) return;
    g_usb_ready_prev = (uint8_t)ready;

    if (!ready) {
        uint8_t had_inflight_data = (g_tx_inflight[1] == 2u) ? 1u : 0u;
        fw_core_link(&g_core, 1u, 0, now_us);  /* ZH: 若这是 owner 则停会话。 EN: stops session if this was owner. */
        g_tx_inflight[1] = 0u;
        txq_reset(1u);
        usb_app_tx_clear_done();
        usb_app_rx_flush();
        parser_reset_role(1u);
        if (had_inflight_data) fw_core_add_drop_tx(&g_core, 1u);
    } else {
        parser_reset_role(1u);
        fw_core_link(&g_core, 1u, 1, now_us);
    }
}

/* ------------------------------------------------------------------------- */
/* ZH: 电源：PVD <2.85 V -> 故障，不开新会话。 EN: power: PVD below 2.85 V -> fault / no new session. */
/* ------------------------------------------------------------------------- */
static volatile uint8_t g_pvd_fault;

void HAL_PWR_PVDCallback(void) { g_pvd_fault = 1u; }
void PVD_AVD_IRQHandler(void) { HAL_PWR_PVD_IRQHandler(); }

static void pvd_init(void)
{
    PWR_PVDTypeDef pvd;
    pvd.PVDLevel = PWR_PVDLEVEL_6;      /* ZH: 2.85 V。 EN: 2.85 V. */
    pvd.Mode = PWR_PVD_MODE_IT_FALLING;
    HAL_PWR_ConfigPVD(&pvd);
    HAL_PWR_EnablePVD();
    HAL_NVIC_SetPriority(PVD_AVD_IRQn, 0, 0);
    HAL_NVIC_EnableIRQ(PVD_AVD_IRQn);
}

static void pvd_poll(uint32_t now_us)
{
    if (!g_pvd_fault) return;
    g_pvd_fault = 0u;
    fw_core_set_ready(&g_core, 0);
    if (fw_core_owner_is_active(&g_core)) fw_core_fault(&g_core, FW_FAULT_SELFTEST, now_us);
    else { g_core.state = FW_ST_FAULT; g_core.fault = FW_FAULT_SELFTEST; }
}

/* ------------------------------------------------------------------------- */
/* ZH: 看门狗。 EN: watchdog. */
/* ------------------------------------------------------------------------- */
static IWDG_HandleTypeDef g_iwdg;

static int watchdog_init(void)
{
    g_iwdg.Instance = IWDG1;
    g_iwdg.Init.Prescaler = IWDG_PRESCALER_32;   /* ZH: LSI ~32 kHz /32 = ~1 kHz。 EN: LSI ~32 kHz /32 = ~1 kHz. */
    g_iwdg.Init.Reload = 250;                    /* ZH: ~250 ms。 EN: ~250 ms. */
    g_iwdg.Init.Window = IWDG_WINDOW_DISABLE;
    return HAL_IWDG_Init(&g_iwdg) == HAL_OK;
}

static uint32_t make_boot_id(const uint8_t uid[12])
{
    uint32_t r1 = board_rand32();
    uint32_t r2 = board_rand32();
    uint32_t b = r1 ^ (r2 + 0x9E3779B9u);
    if (b == 0u) {
        b = ((uint32_t)uid[0]) | ((uint32_t)uid[1] << 8) |
            ((uint32_t)uid[2] << 16) | ((uint32_t)uid[3] << 24);
        b ^= 0xA5A5A5A5u;
        if (b == 0u) b = 1u;
    }
    return b;
}

static void fatal_safe(void)
{
    board_pb15_gpio_high();
    board_rows_clear();
    board_set_polarity(0);
    for (;;) { __NOP(); }
}

int main(void)
{
    uint8_t uid[12];
    fw_core_config_t cfg;
    fw_core_hooks_t hooks;
    uint32_t rng_sid;
    uint32_t now;
    int ok_scan, ok_temp, ok_usb, ok_uart, ok_wdg, ok_rev;

    board_early_safe_state();

    if (HAL_Init() != HAL_OK) fatal_safe();
    if (clock_init() != 0) fatal_safe();
    SCB_EnableICache();     /* ZH: 只开 I-Cache；D-Cache 保持关闭，DMA 缓冲按设计不在缓存域。 EN: D-Cache stays disabled: all DMA buffers are non-cached by construction. */

    timebase_init();
    board_gpio_init();
    if (!board_pin_map_selfcheck()) fatal_safe();

    pvd_init();

    ok_rev = board_rev_supported();     /* ZH: F02：只有 Rev Y/V 有已鉴定 ADC 时钟方案。 EN: F02: only Rev Y/V have a qualified ADC clock plan. */
    ok_scan = scan_init();
    ok_temp = temp_service_init();

    board_read_uid(uid);
    fw_core_config_default(&cfg);
    memcpy(cfg.uid, uid, 12);
    cfg.boot = make_boot_id(uid);
    rng_sid = board_rand32();
    cfg.first_sid = (uint16_t)(rng_sid % 65535u + 1u);  /* ZH: 非零。 EN: nonzero. */
    memset(&hooks, 0, sizeof(hooks));
    hooks.emit = hook_emit;
    hooks.scan_prepare = hook_scan_prepare;
    hooks.scan_start = hook_scan_start;
    hooks.scan_stop = hook_scan_stop;
    hooks.discard_data = hook_discard_data;
    fw_core_init(&g_core, &cfg, &hooks);

    parser_reset_role(1u);
    parser_reset_role(2u);
    txq_reset(1u); txq_reset(2u);
    g_tx_inflight[1] = g_tx_inflight[2] = 0u;

    ok_uart = uart1_init();
    ok_usb = usb_app_init();
    ok_wdg = watchdog_init();
    g_usb_ready_prev = 0u;

    fw_core_set_ready(&g_core, (ok_scan && ok_temp && ok_uart && ok_usb && ok_wdg && ok_rev) ? 1 : 0);
    if (!(ok_scan && ok_temp && ok_uart && ok_usb && ok_wdg && ok_rev)) {
        g_core.state = FW_ST_FAULT;
        g_core.fault = FW_FAULT_SELFTEST;
    }

    for (;;) {
        now = board_now_us();

        usb_link_update(now);
        drain_rx(now);
        scan_service(now);      /* ZH: F03/F04：提交任何槽前先查 ADC/DMA 错。 EN: F03/F04: checks ADC/DMA errors before any slot is submitted. */
        fw_core_tick(&g_core, now);
        pvd_poll(now);
        tx_service();
        /* ZH: F05：仅空闲或长帧后空闲窗（10 Hz及以下）才采 ADC3。 EN: F05: ADC3 only when idle, or in a long post-frame idle gap (10 Hz and below). */
        temp_service_poll(now, fw_core_owner_is_active(&g_core)
                                ? scan_temp_window_available(20000u) : 1);
        (void)HAL_IWDG_Refresh(&g_iwdg);
    }
}