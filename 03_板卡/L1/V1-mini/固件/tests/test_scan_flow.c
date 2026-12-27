/* ZH: 用 stub HAL 对真实目标扫描状态机（F01-F04）做的主机测试。由 tools/build_host.py 构建
 *     为 build/test_scan_flow.exe。这里链接与 MCU 镜像同一份 scan.c、fw_core.c、r16.c、proto.c。
 *     不访问硬件：HAL_ADC_ConfigChannel 记录真实 scan_init/scan_prepare 路径传入的
 *     (rank, channel) 参数；一个小型 SQR 模型按 H7 LL_ADC_REG_SetSequencerRanks 的方式解码。
 * EN: Host tests for the real target scan state machine (F01-F04) using a stub HAL.
 *     Built by tools/build_host.py as build/test_scan_flow.exe. The same scan.c,
 *     fw_core.c, r16.c and proto.c that go into the MCU image are linked here.
 *     No hardware access: HAL_ADC_ConfigChannel records the (rank, channel) arguments
 *     produced by the real scan_init/scan_prepare path; a small SQR model decodes them
 *     the way H7 LL_ADC_REG_SetSequencerRanks does. */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "proto.h"
#include "r16.h"
#include "fw_core.h"
#include "scan.h"
#include "temp_service.h"
#include "board_pins.h"
#include "timebase.h"
#include "clock.h"
#include "stm32h7xx_hal.h"

static int g_pass = 0, g_fail = 0;
#define CHECK(cond) do { if (!(cond)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); g_fail++; } else g_pass++; } while (0)

fw_core_t g_core;
extern ADC_HandleTypeDef hadc1;
void HAL_ADC_ConvHalfCpltCallback(ADC_HandleTypeDef *h);
void HAL_ADC_ConvCpltCallback(ADC_HandleTypeDef *h);
void HAL_ADC_ErrorCallback(ADC_HandleTypeDef *h);

/* ZH: 与 scan.c 链接的假板级/时基/时钟函数。 EN: fake board/timebase/clock functions linked by scan.c. */
void board_early_safe_state(void) {}
void board_gpio_init(void) {}
int  board_pin_map_selfcheck(void) { return 1; }
void board_set_tick(uint8_t tick) { (void)tick; }
void board_set_polarity(int positive) { (void)positive; }
void board_rows_clear(void) {}
void board_pb15_gpio_high(void) {}
void board_pb15_to_tim1_ch3n(void) {}
void timebase_init(void) {}
uint32_t board_now_us(void) { return host_now; }
void delay_us(uint32_t us) { host_now += us; }
uint32_t board_rev_id(void) { return BOARD_REV_ID_V; }
int board_rev_supported(void) { return 1; }
uint32_t board_pll3r_div(void) { return 15u; }
uint32_t board_adc_kernel_hz(void) { return 32000000u; }
uint32_t board_adc_effective_hz(void) { return 16000000u; }

/* ZH: 捕获 fw_core 发射的帧。 EN: captured fw_core emission. */
typedef struct { uint8_t role, is_data; uint16_t len; uint8_t bytes[400]; } cap_t;
#define CAP_MAX 1024
static cap_t g_cap[CAP_MAX];
static int g_ncap;
static int g_discard_calls;
static int g_emit_fail;

static int hook_emit(void *ctx, uint8_t role, const uint8_t *frame, uint16_t len, uint8_t is_data)
{
    cap_t *c;
    (void)ctx;
    if (g_emit_fail) return 0;
    if (g_ncap >= CAP_MAX || len > sizeof(g_cap[0].bytes)) return 0;
    c = &g_cap[g_ncap++];
    memset(c, 0, sizeof(*c));
    c->role = role; c->is_data = is_data; c->len = len;
    memcpy(c->bytes, frame, len);
    return 1;
}
static uint32_t hook_discard(void *ctx, uint8_t role) { (void)ctx; (void)role; g_discard_calls++; return 0u; }
static int hook_prepare(void *ctx, uint8_t role, uint8_t mode, uint32_t ticks,
                        uint32_t actual, uint8_t single, uint16_t sid)
{
    (void)ctx; (void)role; (void)actual;
    return scan_prepare(mode, ticks, single, sid);
}
static void hook_start(void *ctx, uint8_t role, uint8_t mode, uint32_t ticks,
                       uint32_t actual, uint8_t single, uint16_t sid)
{
    (void)ctx; (void)role; (void)mode; (void)ticks; (void)actual; (void)single; (void)sid;
    scan_commit();
}
static void hook_stop(void *ctx, uint8_t reason) { (void)ctx; (void)reason; scan_disarm(); }

static fw_core_config_t g_cfg;
static fw_core_hooks_t g_hooks;

static int count_data(void) { int i, n=0; for (i=0;i<g_ncap;i++) if (g_cap[i].is_data) n++; return n; }
static cap_t *last_cap(void) { return g_ncap ? &g_cap[g_ncap-1] : NULL; }
static int ack_result_from(const cap_t *f) { return (f && f->len >= 18 && f->bytes[3] == PROTO_ACK) ? f->bytes[17] : -1; }

static void setup(uint32_t now0)
{
    scan_disarm();
    g_ncap = 0; g_discard_calls = 0; g_emit_fail = 0;
    host_adc1.ISR = 0u;
    host_dma_ndtr = 1152u;
    host_hal_dma_start_result = HAL_OK;
    host_hal_adc_init_result = HAL_OK;
    host_hal_dma_init_result = HAL_OK;
    host_hal_config_result = HAL_OK;
    host_now = now0;
    fw_core_config_default(&g_cfg);
    g_cfg.boot = 123u; g_cfg.first_sid = 9u;
    { int i; for (i=0;i<12;i++) g_cfg.uid[i] = (uint8_t)(0x10 + i); }
    memset(&g_hooks, 0, sizeof(g_hooks));
    g_hooks.emit = hook_emit; g_hooks.scan_prepare = hook_prepare;
    g_hooks.scan_start = hook_start; g_hooks.scan_stop = hook_stop;
    g_hooks.discard_data = hook_discard;
    fw_core_init(&g_core, &g_cfg, &g_hooks);
}

static void send_start(uint32_t seq, uint8_t mode, uint8_t single, uint32_t mhz)
{
    proto_frame_t f;
    memset(&f, 0, sizeof(f));
    f.type = PROTO_START; f.length = 12u; f.sid = 0u; f.seq = seq;
    proto_wr32(f.payload + 0, g_cfg.boot);
    f.payload[4] = mode; f.payload[5] = single;
    proto_wr16(f.payload + 6, FW_L1_FMT);
    proto_wr32(f.payload + 8, mhz);
    fw_core_handle_frame(&g_core, FW_CORE_ROLE_USB, &f, host_now);
}
static void send_stop(uint32_t seq)
{
    proto_frame_t f;
    memset(&f, 0, sizeof(f));
    f.type = PROTO_STOP; f.length = 0u; f.sid = g_core.sid; f.seq = seq;
    fw_core_handle_frame(&g_core, FW_CORE_ROLE_USB, &f, host_now);
}

static void bound(uint32_t at)
{
    host_now = at;
    host_tim1.SR |= TIM_SR_CC1IF;
    scan_tim1_cc_isr();
}
static void complete(unsigned block, uint32_t at, uint32_t ndtr_after)
{
    host_now = at;
    if (block == 0u) HAL_ADC_ConvHalfCpltCallback(&hadc1);
    else HAL_ADC_ConvCpltCallback(&hadc1);
    host_dma_ndtr = ndtr_after;
}
static void frame_boundaries(uint32_t t0, uint32_t n_bounds)
{
    uint32_t k;
    for (k = 0; k < n_bounds; ++k) bound(t0 + (k + 1u) * 80u);
}

/* ZH: F01：序列配置。 EN: F01: sequence configuration. */
static const uint32_t exp_rank[12] = { ADC_REGULAR_RANK_1, ADC_REGULAR_RANK_2, ADC_REGULAR_RANK_3, ADC_REGULAR_RANK_4,
    ADC_REGULAR_RANK_5, ADC_REGULAR_RANK_6, ADC_REGULAR_RANK_7, ADC_REGULAR_RANK_8,
    ADC_REGULAR_RANK_9, ADC_REGULAR_RANK_10, ADC_REGULAR_RANK_11, ADC_REGULAR_RANK_12 };
static const uint32_t exp_ch[12] = { ADC_CHANNEL_18, ADC_CHANNEL_3, ADC_CHANNEL_7, ADC_CHANNEL_19,
    ADC_CHANNEL_4, ADC_CHANNEL_8, ADC_CHANNEL_9, ADC_CHANNEL_5,
    ADC_CHANNEL_17, ADC_CHANNEL_15, ADC_CHANNEL_14, ADC_CHANNEL_16 };
static const uint32_t exp_chnum[12] = {18,3,7,19,4,8,9,5,17,15,14,16};
static const uint32_t exp_sqr[4] = {0x131C348Bu,0x11149204u,0x0001038Fu,0x00000000u};

/* ZH: 用 LL_ADC_REG_SetSequencerRanks 的同一 SQR 字段算法解码 rank
 *     （SQR 选择=rank>>8，shift=rank&31，低5位=通道）。
 * EN: Decode ranks through the same SQR field arithmetic LL_ADC_REG_SetSequencerRanks
 *     performs (SQR selection = rank>>8, shift = rank&31, low 5 bits = channel). */
static int verify_adc1_plan(int first, uint32_t sampletime)
{
    int i, ok = 1;
    uint32_t sqr[4] = {11u,0u,0u,0u};
    if (host_hal_adc_config_calls < first + 12) return 0;
    for (i = 0; i < 12; ++i) {
        uint32_t r = host_hal_ranks[first+i], sh, ix;
        if (r != exp_rank[i] || host_hal_channels[first+i] != exp_ch[i] ||
            host_hal_sampling[first+i] != sampletime) ok = 0;
        sh = r & 31u; ix = r >> 8; if (ix > 3u || sh > 27u) ok = 0; else {
            sqr[ix] = (sqr[ix] & ~(31u << sh)) | (exp_chnum[i] << sh);
        }
    }
    for (i = 0; i < 4; ++i) if (sqr[i] != exp_sqr[i]) ok = 0;
    CHECK(ok);
    return ok;
}

static void test_adc1_rank_plans(void)
{
    int before;

    /* ZH: scan_init() 经真实路径装载 P2 序列（采样8.5周期）。 EN: scan_init() loads the P2 sequence (sampling 8.5 cycles) via the real path. */
    CHECK(host_hal_adc_config_calls == 12);
    verify_adc1_plan(0, ADC_SAMPLETIME_8CYCLES_5);
    CHECK(host_hal_dma_init_calls == 1 && host_hal_adc_init_calls == 1);

    /* ZH: 合法 START B 后，同一真实路径写 B（16.5周期）。 EN: After a validated START B: the same real path writes B (16.5 cycles). */
    setup(1000000u);
    before = host_hal_adc_config_calls;
    send_start(1u, 1u, 0u, 500000u);
    CHECK(g_core.state == FW_ST_CONTINUOUS);
    CHECK(host_hal_adc_config_calls == before + 12);
    verify_adc1_plan(before, ADC_SAMPLETIME_16CYCLES_5);
    CHECK(host_tim1.CCR1 == 720u && host_tim1.CCR3 == 640u && host_tim1.CCR4 == 30u && host_tim1.CCR6 == 430u);
    CHECK(host_tim1.ARR == 799u);

    /* ZH: STOP 后再 START P2：同样解码新写的 SQR1..4。 EN: STOP -> second START P2: decode the newly written SQR1..4 as well. */
    send_stop(2u);
    CHECK(g_core.state == FW_ST_IDLE);
    before = host_hal_adc_config_calls;
    send_start(3u, 2u, 0u, 500000u);
    CHECK(g_core.state == FW_ST_CONTINUOUS);
    CHECK(host_hal_adc_config_calls == before + 12);
    verify_adc1_plan(before, ADC_SAMPLETIME_8CYCLES_5);
    CHECK(host_tim1.CCR1 == 720u && host_tim1.CCR3 == 690u && host_tim1.CCR4 == 30u && host_tim1.CCR6 == 540u);
}

/* ZH: F01：也检查 temp_service.c 的 ADC3 序列配置路径。 EN: F01: also check the ADC3 sequence config path from temp_service.c. */
static void test_adc3_rank_plan(void)
{
    int before = host_hal_adc_config_calls;
    CHECK(temp_service_init() == 1);
    CHECK(host_hal_adc_config_calls == before + 2);
    CHECK(host_hal_ranks[before] == ADC_REGULAR_RANK_1 && host_hal_channels[before] == ADC_CHANNEL_VREFINT);
    CHECK(host_hal_ranks[before+1] == ADC_REGULAR_RANK_2 && host_hal_channels[before+1] == ADC_CHANNEL_TEMPSENSOR);
    CHECK(host_hal_sampling[before] == ADC_SAMPLETIME_387CYCLES_5 && host_hal_sampling[before+1] == ADC_SAMPLETIME_387CYCLES_5);
    /* ZH: adc_probe.json 的 ADC3 对照组 SQR1=0x000124C1，长度2。 EN: Control SQR1 from adc_probe.json for ADC3 is 0x000124C1 with length 2. */
    {
        uint32_t sqr = 1u;
        sqr |= 19u << 6; sqr |= 18u << 12;
        CHECK(sqr == 0x124C1u);
    }
}

/* ZH: F04：单次回调时序。 EN: F04: single callback timing. */
static void test_single_callback_early(void)
{
    uint32_t t0;
    setup(1000000u);
    send_start(1u, 2u, 1u, 0u);
    CHECK(g_core.state == FW_ST_SINGLE);
    t0 = host_now - 8u;
    frame_boundaries(t0, 23u);
    CHECK(g_core.state == FW_ST_SINGLE && count_data() == 0);
    complete(0u, t0 + 1910u, 576u);   /* ZH: 回调早于第24拍边界。 EN: callback BEFORE the 24th boundary. */
    scan_service(host_now);
    CHECK(g_core.state == FW_ST_IDLE && count_data() == 1);
    CHECK(g_core.invalid_frame == 0 && g_core.acquired == 1 && g_core.data_seq == 1);
    CHECK(proto_rd32(g_cap[g_ncap-1].bytes + 12) == t0);
    CHECK(scan_is_armed() == 0);
    /* ZH: stop/释放后到达：忽略，不产生第二份 DATA。 EN: arrival after stop/release: ignored, no 2nd data. */
    bound(t0 + 1920u); complete(0u, t0 + 1921u, 576u); scan_service(host_now);
    CHECK(count_data() == 1 && g_core.state == FW_ST_IDLE);
}

static void test_single_callback_late(void)
{
    uint32_t t0;
    setup(1100000u);
    send_start(2u, 2u, 1u, 0u);
    CHECK(g_core.state == FW_ST_SINGLE);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);         /* ZH: 先边界：active=0，DMA 仍武装。 EN: boundary first: active=0, DMA still armed. */
    CHECK(g_core.state == FW_ST_SINGLE && count_data() == 0);
    complete(0u, t0 + 1950u, 576u);   /* ZH: 1ms 宽限内的晚完成。 EN: late completion inside the 1 ms grace. */
    scan_service(host_now);
    CHECK(g_core.state == FW_ST_IDLE && count_data() == 1 && g_core.invalid_frame == 0);
    CHECK(proto_rd32(g_cap[g_ncap-1].bytes + 12) == t0);
}

static void test_single_callback_lost(void)
{
    uint32_t t0, dl;
    setup(1200000u);
    send_start(3u, 2u, 1u, 0u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);         /* ZH: deadline=边界时间+1000us。 EN: deadline = boundary time + 1000 us. */
    dl = t0 + 1920u + 1000u;
    scan_service(dl - 1u);
    CHECK(g_core.state == FW_ST_SINGLE && count_data() == 0);
    scan_service(dl);                  /* ZH: 丢回调变成可观察故障。 EN: lost callback becomes observable fault. */
    CHECK(g_core.state == FW_ST_FAULT && g_core.fault == FW_FAULT_ADC_DMA);
    CHECK(g_core.owner == 0u && g_core.sid == 0u && count_data() == 0);
    CHECK(scan_is_armed() == 0);
}

static void test_stop_race_and_duplicate_start(void)
{
    uint32_t t0;
    uint16_t sid;
    setup(1300000u);
    send_start(4u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 10u);
    send_stop(5u);
    CHECK(g_core.state == FW_ST_IDLE && count_data() == 0);
    complete(0u, t0 + 900u, 576u);     /* ZH: STOP 后迟到回调：必须忽略。 EN: late callback after STOP: must be ignored. */
    scan_service(host_now);
    CHECK(count_data() == 0 && g_core.state == FW_ST_IDLE);
    setup(1400000u);
    send_start(6u, 2u, 0u, 500000u); sid = g_core.sid;
    send_start(6u, 2u, 0u, 500000u);
    CHECK(g_core.state == FW_ST_CONTINUOUS && g_core.sid == sid);
}

/* ZH: F04：硬件准备失败以 ACK FAULT + 安全状态返回调用方。 EN: F04: hardware prepare failures reach the caller as failure ACK + safe state. */
static void test_target_prepare_failures(void)
{
    uint16_t sid_before, next_before;

    setup(1500000u);
    sid_before = g_core.sid; next_before = g_core.next_sid;
    host_hal_config_result = HAL_ERROR;
    send_start(1u, 2u, 0u, 500000u);
    CHECK(g_core.state == FW_ST_IDLE && ack_result_from(last_cap()) == PROTO_ACK_FAULT);
    CHECK(g_core.owner == 0u && g_core.sid == sid_before && g_core.next_sid == next_before);
    CHECK(count_data() == 0 && scan_is_armed() == 0);

    setup(1600000u);
    host_hal_dma_start_result = HAL_ERROR;
    send_start(2u, 2u, 0u, 500000u);
    CHECK(g_core.state == FW_ST_IDLE && ack_result_from(last_cap()) == PROTO_ACK_FAULT);
    CHECK(g_core.owner == 0u && g_core.next_sid == 9u);
    CHECK(count_data() == 0 && scan_is_armed() == 0);
    host_hal_dma_start_result = HAL_OK;
    send_start(3u, 2u, 0u, 500000u);   /* ZH: 新 seq 重试成功，sid 还原。 EN: retry with a fresh seq succeeds, sid restored. */
    CHECK(g_core.state == FW_ST_CONTINUOUS && g_core.sid == 9u);
}

/* ZH: F03：DMA 完成序号 / 快照所有权。 EN: F03: DMA sequence / snapshot ownership. */
static void test_continuous_two_frames_and_wrap(void)
{
    uint32_t t0, t1;
    int k;
    setup(2000000u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    complete(0u, t0 + 1921u, 576u);
    scan_service(t0 + 1921u);
    CHECK(g_core.state == FW_ST_CONTINUOUS);
    CHECK(g_core.acquired == 1u && g_core.invalid_frame == 0u && count_data() == 1);
    CHECK(proto_rd32(g_cap[g_ncap-1].bytes + 12) == t0);

    /* ZH: N=25：t0+2000 的边界启动第1帧 tick0。 EN: N=25: boundary at t0+2000 starts tick 0 of frame 1. */
    bound(t0 + 2000u);
    for (k = 1; k <= 24; ++k) bound(t0 + 2000u + (uint32_t)k * 80u);
    complete(1u, t0 + 3921u, 1152u);
    scan_service(t0 + 3921u);
    CHECK(g_core.state == FW_ST_CONTINUOUS);
    CHECK(g_core.acquired == 2u && g_core.invalid_frame == 0u && count_data() == 2);
    t1 = proto_rd32(g_cap[g_ncap-1].bytes + 12);
    CHECK(t1 == t0 + 2000u);
    CHECK(proto_rd32(g_cap[g_ncap-1].bytes + 8) == 1u);  /* ZH: DATA 序号1。 EN: DATA sequence 1. */

    /* ZH: 32位时间回绕：t0 近0xFFFFFF00；t_us 仍须来自回绕算术。 EN: 32-bit time wrap: t0 near 0xFFFFFF00; t_us must still come from the wrap arithmetic. */
    setup(0xFFFFFF00u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    complete(0u, t0 + 1921u, 576u);
    scan_service(t0 + 1921u);
    CHECK(g_core.state == FW_ST_CONTINUOUS && count_data() == 1);
    CHECK(proto_rd32(g_cap[g_ncap-1].bytes + 12) == t0);
    CHECK(g_core.acquired == 1u && g_core.invalid_frame == 0u);
}

static void test_dma_delayed_half_frame_is_still_valid(void)
{
    uint32_t t0;
    setup(2100000u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    /* ZH: DMA 已进入块1 200个半字：块0仍不归 DMA 所有。 EN: DMA has advanced 200 halfwords into block 1: block 0 is still unowned-by-DMA. */
    complete(0u, t0 + 1921u, 400u);
    host_now = t0 + 2050u;
    scan_service(host_now);
    CHECK(g_core.state == FW_ST_CONTINUOUS && count_data() == 1);
    CHECK(g_core.acquired == 1u && g_core.invalid_frame == 0u);
}

static void test_dma_backlog_one_frame(void)
{
    uint32_t t0;
    setup(2200000u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    complete(0u, t0 + 1921u, 576u);    /* ZH: seq1。 EN: seq 1. */
    complete(1u, t0 + 1922u, 1152u);   /* ZH: seq2：块0正在被覆盖。 EN: seq 2: block 0 is being overwritten now. */
    scan_service(t0 + 1922u);
    CHECK(g_core.state == FW_ST_FAULT && g_core.fault == FW_FAULT_BACKLOG);
    CHECK(g_core.owner == 0u && g_core.sid == 0u);
    CHECK(count_data() == 0);
    CHECK(g_core.acquired == 2u && g_core.invalid_frame == 2u && g_core.data_seq == 2u);
}

static void test_dma_backlog_over_two_frames(void)
{
    uint32_t t0;
    setup(2300000u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    complete(0u, t0 + 1921u, 576u);    /* ZH: seq1。 EN: seq 1. */
    complete(1u, t0 + 1922u, 1152u);   /* ZH: seq2。 EN: seq 2. */
    complete(0u, t0 + 1923u, 576u);    /* ZH: seq3：块0再次被覆盖。 EN: seq 3: block 0 overwritten again. */
    scan_service(t0 + 1923u);
    CHECK(g_core.state == FW_ST_FAULT && g_core.fault == FW_FAULT_BACKLOG);
    CHECK(count_data() == 0 && g_core.acquired == 3u && g_core.invalid_frame == 3u);
    CHECK(g_core.data_seq == 3u && g_core.owner == 0u);
}

static void test_dma_error_with_completion(void)
{
    uint32_t t0;
    setup(2400000u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    complete(0u, t0 + 1921u, 576u);
    host_adc1.ISR |= ADC_ISR_OVR;       /* ZH: 过载与完成块同时发生。 EN: overrun and completed block at once. */
    scan_service(t0 + 1921u);
    CHECK(g_core.state == FW_ST_FAULT && g_core.fault == FW_FAULT_ADC_DMA);
    CHECK(count_data() == 0 && g_core.adc_overrun == 1u && g_core.invalid_frame == 1u);
    CHECK(g_core.owner == 0u && g_core.sid == 0u);

    setup(2450000u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    complete(0u, t0 + 1921u, 576u);
    HAL_ADC_ErrorCallback(&hadc1);       /* ZH: DMA 错误同样使快照作废。 EN: DMA error carries the same invalidation. */
    scan_service(t0 + 1921u);
    CHECK(g_core.state == FW_ST_FAULT && g_core.fault == FW_FAULT_ADC_DMA);
    CHECK(count_data() == 0 && g_core.invalid_frame == 1u);
}

static void test_duplicate_completion_is_order_bad(void)
{
    uint32_t t0;
    setup(2500000u);
    send_start(1u, 2u, 0u, 500000u);
    t0 = host_now - 8u;
    frame_boundaries(t0, 24u);
    complete(0u, t0 + 1921u, 576u);
    complete(0u, t0 + 1922u, 576u);     /* ZH: 块0两次没有块1 -> 顺序异常。 EN: block 0 twice without block 1 -> order bad. */
    scan_service(t0 + 1922u);
    CHECK(g_core.state == FW_ST_FAULT && g_core.fault == FW_FAULT_BACKLOG);
    CHECK(count_data() == 0 && g_core.invalid_frame == 2u);
}

/* ZH: F05：低速 idle 隙中的安全 ADC3 采样窗。 EN: F05: safe ADC3 sampling window in a low-rate idle gap. */
static void test_temp_window_gate(void)
{
    uint32_t t0;
    setup(2600000u);
    send_start(1u, 2u, 0u, 10000u);    /* ZH: 10Hz -> N=1250 -> 长空闲隙。 EN: 10 Hz -> N=1250 -> long idle gap. */
    t0 = host_now - 8u;
    CHECK(scan_temp_window_available(20000u) == 0);
    frame_boundaries(t0, 24u);
    CHECK(scan_temp_window_available(20000u) == 1);   /* ZH: 1226tick 空闲 -> 剩98,080us。 EN: 1226 ticks idle -> 98,080 us remain. */

    setup(2700000u);
    send_start(1u, 2u, 0u, 500000u);   /* ZH: 500Hz -> 仅一个空闲tick(80us)。 EN: 500 Hz -> only one idle tick (80 us). */
    t0 = host_now - 8u;
    CHECK(scan_temp_window_available(20000u) == 0);
    frame_boundaries(t0, 24u);
    CHECK(scan_temp_window_available(20000u) == 0);
    bound(t0 + 2000u);
    CHECK(scan_temp_window_available(20000u) == 0);
}

int main(void)
{
    CHECK(scan_init() == 1);
    test_adc1_rank_plans();
    test_adc3_rank_plan();
    test_single_callback_early();
    test_single_callback_late();
    test_single_callback_lost();
    test_stop_race_and_duplicate_start();
    test_target_prepare_failures();
    test_continuous_two_frames_and_wrap();
    test_dma_delayed_half_frame_is_still_valid();
    test_dma_backlog_one_frame();
    test_dma_backlog_over_two_frames();
    test_dma_error_with_completion();
    test_duplicate_completion_is_order_bad();
    test_temp_window_gate();
    printf("SCAN FLOW TESTS: %d passed, %d failed\n", g_pass, g_fail);
    return g_fail ? 1 : 0;
}