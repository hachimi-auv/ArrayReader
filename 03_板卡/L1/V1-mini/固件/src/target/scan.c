/* ZH: L1 V1-mini 的 ADC1 扫描链（12 行 × 2 极性 × 2 次触发 × 12 列）。
 *
 * TIM1 用 10 MHz 计数（200 MHz APB2 定时器时钟，PSC=19）：1 count = 0.1 us。
 * CNT 0 是 PB15(AFE_RST) 下降沿。每拍（B/P2：ARR=799 = 80 us）：
 *   CNT4=30 -> 首个 TRGO2 在 3 us；CNT6=430(B)/540(P2) -> 第二个 TRGO2 在 43/54 us；
 *   CNT3=640(B)/690(P2) -> PB15 在 64/69 us 拉高；CNT1=720 -> 行/相位调度器在 72 us。
 * （以早 8 us 的拍起点为原点，这些就是设计说明的 11/51、11/62、72/77 us 点。）
 * F 用 ARR=409（41 us）：3/17 us 触发、32 us 拉高、33 us 边界；因无硅片实测时序，F 不公告。
 * CH3 主输出关闭（CC3E=0），CC3NE=1，CC3NP=1 -> CNT0..CCR3-1 为低。
 * CH4/CH6 提供 OC4REFC/OC6REFC -> CR2.MMS2=1100 -> TRGO2 -> ADC1 EXTSEL=01010 上升沿。
 * ADC DMA 的帧序：[tick 0..23][trigger 0/1][col 0..11] = 576 u16（1152 B）。
 *
 * F02：只有已鉴定修订的有效 ADC 时钟为 16 MHz：Rev Y PLL3_R=30（16 MHz，/1），
 *      Rev V PLL3_R=15（32 MHz，模拟 /2）。见 clock.c。
 * F03：每个 DMA 块由单调完成序号拥有所有权。主循环先快照该块，在复制前后复查
 *      所有权/代次与 ADC/DMA 错误，绝不把混合或过期块交给 R16/fw_core_slot。
 * F04：scan_prepare() 只配置/武装（无触发）；成功 ACK 入队后才调 scan_commit()。
 *      单次帧只有在其完成序号被计入后才算完成；仅有边界不等于完成。
 * EN: ADC1 scan chain for L1 V1-mini (12 rows x 2 polarities x 2 triggers x 12 columns).
 *     TIM1 counts at 10 MHz (PSC=19 from the 200 MHz APB2 timer clock): 1 count = 0.1 us.
 *     CNT 0 is the PB15 (AFE_RST) falling edge. Per tick (B/P2: ARR=799 = 80 us):
 *     CNT4=30 -> first TRGO2 at 3 us; CNT6=430(B)/540(P2) -> second TRGO2 at 43/54 us;
 *     CNT3=640(B)/690(P2) -> PB15 rises at 64/69 us; CNT1=720 -> scheduler at 72 us.
 *     (Relative to the tick start 8 us earlier these are the 11/51, 11/62 and 72/77 us
 *     points of the design note.) F uses ARR=409 (41 us): 3/17 us triggers, 32 us
 *     rising, 33 us boundary; F is NOT announced because no silicon timing has been measured.
 *     CH3 primary output disabled (CC3E=0), CC3NE=1, CC3NP=1 -> low from CNT0..CCR3-1.
 *     CH4/CH6 feed OC4REFC/OC6REFC -> CR2.MMS2=1100 -> TRGO2 -> ADC1 EXTSEL=01010 rising.
 *     Frame order from ADC DMA: [tick 0..23][trigger 0/1][col 0..11] = 576 u16 (1152 B).
 *     F03: each DMA block is owned by a monotonic completion sequence. The main loop
 *     snapshots the block, re-checks ownership/generation and ADC/DMA errors before and
 *     after the copy, and never hands a mixed or stale block to R16/fw_core_slot.
 *     F04: scan_prepare() only configures/arms (no triggers); scan_commit() is called after
 *     the success ACK is queued. A single frame is complete only when its completion
 *     sequence is accounted; the boundary alone is not completion. */
#include "scan.h"
#include "board_pins.h"
#include "timebase.h"
#include "proto.h"
#include "r16.h"
#include "fw_core.h"
#include "stm32h7xx_hal.h"
#include <string.h>

extern fw_core_t g_core;

#define SCAN_TICKS 24u
#define SCAN_SAMPLES_PER_FRAME 576u
#define SCAN_DMA_WORDS (2u * SCAN_SAMPLES_PER_FRAME)
#define SCAN_SINGLE_GRACE_US 1000u      /* ZH: 第24拍边界后仍允许的迟到 DMA 回调宽限。 EN: after the 24th boundary we still allow a late DMA callback. */
#define SCAN_TEMP_MIN_GAP_US 20000u     /* ZH: ADC3 采样所需的最小剩余帧后空闲。 EN: min remaining post-frame idle gap for ADC3 sampling. */

ADC_HandleTypeDef hadc1;
DMA_HandleTypeDef hdma_adc1;

/* ZH: 专供 DMA 可见、32 字节对齐的 D2 SRAM 缓冲区（.dma_buffer）。
 * EN: Dedicated DMA-visible, 32-byte-aligned buffer in D2 SRAM (.dma_buffer). */
__attribute__((section(".dma_buffer"), aligned(32))) static uint16_t s_adc_dma[SCAN_DMA_WORDS];

static uint8_t  s_initialized;
static volatile uint8_t  s_active;       /* ZH: TIM1 CEN=1，可能触发。 EN: TIM1 CEN=1 and triggers possible. */
static volatile uint8_t  s_dma_armed;    /* ZH: ADC/DMA 已武装直到 scan_disarm（含迟到回调窗口）。 EN: ADC/DMA armed; until scan_disarm (includes late-callback window). */
static volatile uint8_t  s_single;
static volatile uint32_t s_ticks_per_frame;
static volatile uint32_t s_period_us;
static volatile uint32_t s_t0;
static volatile uint32_t s_next_tick;
static volatile uint32_t s_idle_left;
static volatile uint32_t s_complete_seq;      /* ZH: 本次武装已完成的 DMA 块数（单调）。 EN: # of completed DMA blocks this arm (monotonic). */
static volatile uint32_t s_block_seq[2];      /* ZH: 各 DMA 块当前内容所属序号。 EN: seq whose contents currently live in each DMA block. */
static volatile uint32_t s_block_t0[2];
static volatile uint32_t s_consumed_seq;       /* ZH: 已交 fw_core_slot 的最后 seq（有效或无效）。 EN: last seq handed to fw_core_slot (valid or invalid). */
static volatile uint8_t  s_order_bad;           /* ZH: 回调不按 0,1,0,1…。 EN: callbacks did not match 0,1,0,1.... */
static volatile uint8_t  s_single_ticks_done;   /* ZH: 已见边界，最后的 DMA 回调仍可能到达。 EN: boundary seen, last DMA callback may still arrive. */
static volatile uint32_t s_single_deadline_us;
static volatile uint32_t s_overrun_count;
static volatile uint32_t s_dma_err_count;
static uint8_t s_mode;

/* ------------------------------------------------------------------------- */
/* ZH: DMA 完成记录（ISR 上下文）。 EN: DMA completion bookkeeping (ISR context). */
/* ------------------------------------------------------------------------- */

static void scan_slot_mark(unsigned block)
{
    uint32_t seq;
    if (!s_dma_armed || block > 1u) return;
    seq = s_complete_seq + 1u;
    if (block != ((seq - 1u) & 1u)) s_order_bad = 1u;
    s_complete_seq = seq;
    s_block_seq[block] = seq;
    s_block_t0[block] = s_t0 + (uint32_t)((uint64_t)(seq - 1u) * (uint64_t)s_period_us);
}

void HAL_ADC_ConvHalfCpltCallback(ADC_HandleTypeDef *h)
{
    if (h == &hadc1) scan_slot_mark(0u);
}
void HAL_ADC_ConvCpltCallback(ADC_HandleTypeDef *h)
{
    if (h == &hadc1) scan_slot_mark(1u);
}
void HAL_ADC_ErrorCallback(ADC_HandleTypeDef *h)
{
    if (h == &hadc1) s_dma_err_count++;
}

/* ------------------------------------------------------------------------- */
/* ZH: ADC1 序列计划（F01）。 EN: ADC1 sequence plan (F01). */
/* ------------------------------------------------------------------------- */

static const uint32_t k_adc_hal_ch[12] = {
    ADC_CHANNEL_18, ADC_CHANNEL_3, ADC_CHANNEL_7, ADC_CHANNEL_19,
    ADC_CHANNEL_4, ADC_CHANNEL_8, ADC_CHANNEL_9, ADC_CHANNEL_5,
    ADC_CHANNEL_17, ADC_CHANNEL_15, ADC_CHANNEL_14, ADC_CHANNEL_16
};

/* ZH: H743 HAL 的 Rank 不是数字1..12：ADC_REGULAR_RANK_n 含 SQR 寄存器选择高位及字段位移
 *     （值 6,12,18,24,256,262,268,274,280,512,518,524）。LL_ADC_REG_SetSequencerRanks
 *     直接消费这些 HAL 常量。禁止改回 i+1（F01 的原因）。
 * EN: H743 HAL ranks are NOT numeric 1..12: ADC_REGULAR_RANK_n carries the SQR register
 *     selector high bits plus its field offset (values 6,12,18,24,256,262,268,274,280,
 *     512,518,524). The generic LL_ADC_REG_SetSequencerRanks consumes these HAL constants. */
static const uint32_t k_adc1_rank[12] = {
    ADC_REGULAR_RANK_1, ADC_REGULAR_RANK_2, ADC_REGULAR_RANK_3, ADC_REGULAR_RANK_4,
    ADC_REGULAR_RANK_5, ADC_REGULAR_RANK_6, ADC_REGULAR_RANK_7, ADC_REGULAR_RANK_8,
    ADC_REGULAR_RANK_9, ADC_REGULAR_RANK_10, ADC_REGULAR_RANK_11, ADC_REGULAR_RANK_12
};

static HAL_StatusTypeDef scan_adc_channels(uint8_t mode)
{
    unsigned i;
    uint32_t st;
    if (mode == 1u) st = ADC_SAMPLETIME_16CYCLES_5;   /* ZH: B：16.5 周期。 EN: B: 16.5 cycles. */
    else st = ADC_SAMPLETIME_8CYCLES_5;               /* ZH: P2/F：8.5 周期。 EN: P2/F: 8.5 cycles. */
    for (i = 0; i < 12u; ++i) {
        ADC_ChannelConfTypeDef c;
        memset(&c, 0, sizeof(c));
        c.Channel = k_adc_hal_ch[i];
        c.Rank = k_adc1_rank[i];
        c.SamplingTime = st;
        c.SingleDiff = ADC_SINGLE_ENDED;
        c.OffsetNumber = ADC_OFFSET_NONE;
        c.Offset = 0;
        c.OffsetRightShift = DISABLE;
        if (HAL_ADC_ConfigChannel(&hadc1, &c) != HAL_OK) return HAL_ERROR;
    }
    return HAL_OK;
}

static void scan_timer_load(uint8_t mode);

int scan_init(void)
{
    if (!board_pin_map_selfcheck()) return 0;

    __HAL_RCC_TIM1_CLK_ENABLE();
    __HAL_RCC_ADC12_CLK_ENABLE();
    __HAL_RCC_DMA1_CLK_ENABLE();

    TIM1->CR1 = 0;
    TIM1->CR2 = 0;
    TIM1->DIER = 0;
    TIM1->CCER = 0;
    TIM1->PSC = 19;            /* ZH: 200 MHz / 20 = 10 MHz。 EN: 200 MHz / 20 = 10 MHz. */
    TIM1->ARR = 799;
    TIM1->RCR = 0;
    TIM1->BDTR = 0;
    TIM1->EGR = TIM_EGR_UG;
    TIM1->SR = 0;
    TIM1->CNT = 0;

    /* ZH: DMA1 Stream0 <- DMAMUX ADC1 请求；循环、半字、FIFO 半满。
     * EN: DMA1 Stream0 <- DMAMUX request ADC1, circular, halfword, FIFO half-full. */
    memset(&hdma_adc1, 0, sizeof(hdma_adc1));
    hdma_adc1.Instance = DMA1_Stream0;
    hdma_adc1.Init.Request = DMA_REQUEST_ADC1;
    hdma_adc1.Init.Direction = DMA_PERIPH_TO_MEMORY;
    hdma_adc1.Init.PeriphInc = DMA_PINC_DISABLE;
    hdma_adc1.Init.MemInc = DMA_MINC_ENABLE;
    hdma_adc1.Init.PeriphDataAlignment = DMA_PDATAALIGN_HALFWORD;
    hdma_adc1.Init.MemDataAlignment = DMA_MDATAALIGN_HALFWORD;
    hdma_adc1.Init.Mode = DMA_CIRCULAR;
    hdma_adc1.Init.Priority = DMA_PRIORITY_HIGH;
    hdma_adc1.Init.FIFOMode = DMA_FIFOMODE_ENABLE;
    hdma_adc1.Init.FIFOThreshold = DMA_FIFO_THRESHOLD_HALFFULL;
    hdma_adc1.Init.MemBurst = DMA_MBURST_SINGLE;
    hdma_adc1.Init.PeriphBurst = DMA_PBURST_SINGLE;
    if (HAL_DMA_Init(&hdma_adc1) != HAL_OK) return 0;

    memset(&hadc1, 0, sizeof(hadc1));
    hadc1.Instance = ADC1;
    hadc1.Init.ClockPrescaler = ADC_CLOCK_ASYNC_DIV1; /* ZH: ADC 内核=PLL3_R（F02 后有效16 MHz）。 EN: ADC kernel = PLL3_R (eff. 16 MHz after F02). */
    hadc1.Init.Resolution = ADC_RESOLUTION_16B;
    hadc1.Init.ScanConvMode = ADC_SCAN_ENABLE;
    hadc1.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
    hadc1.Init.LowPowerAutoWait = DISABLE;
    hadc1.Init.ContinuousConvMode = DISABLE;          /* ZH: 每触发一个序列。 EN: one sequence per trigger. */
    hadc1.Init.NbrOfConversion = 12;
    hadc1.Init.DiscontinuousConvMode = DISABLE;
    hadc1.Init.NbrOfDiscConversion = 1;
    hadc1.Init.ExternalTrigConv = ADC_EXTERNALTRIG_T1_TRGO2;
    hadc1.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_RISING;
    hadc1.Init.ConversionDataManagement = ADC_CONVERSIONDATA_DMA_CIRCULAR;
    hadc1.Init.Overrun = ADC_OVR_DATA_OVERWRITTEN;
    hadc1.Init.LeftBitShift = ADC_LEFTBITSHIFT_NONE;
    hadc1.Init.OversamplingMode = DISABLE;
    if (HAL_ADC_Init(&hadc1) != HAL_OK) return 0;
    __HAL_LINKDMA(&hadc1, DMA_Handle, hdma_adc1);

    if (scan_adc_channels(2u) != HAL_OK) return 0;
    if (HAL_ADCEx_Calibration_Start(&hadc1, ADC_CALIB_OFFSET, ADC_SINGLE_ENDED) != HAL_OK) return 0;

    HAL_NVIC_SetPriority(DMA1_Stream0_IRQn, 1, 0);
    HAL_NVIC_EnableIRQ(DMA1_Stream0_IRQn);
    HAL_NVIC_SetPriority(TIM1_CC_IRQn, 0, 0);
    HAL_NVIC_EnableIRQ(TIM1_CC_IRQn);

    /* ZH: init 后空闲：定时器通道强制无效态，引脚交还 GPIO 高。
     * EN: Idle after init: timer channel force-inactive, pin returned to GPIO high. */
    scan_timer_load(2u);
    board_pb15_to_tim1_ch3n();
    board_pb15_gpio_high();

    s_initialized = 1u;
    s_active = 0u;
    s_dma_armed = 0u;
    return 1;
}

static void scan_timer_load(uint8_t mode)
{
    uint32_t arr, c1, c3, c4, c6;

    if (mode == 1u) {            /* ZH: B：CNT30/430 触发1/2，640拉高，720边界（10MHz）。 EN: B: CNT 30/430 trigger1/2, 640 rise, 720 boundary (10 MHz). */
        arr = 799u; c1 = 720u; c3 = 640u; c4 = 30u; c6 = 430u;
    } else if (mode == 2u) {     /* ZH: P2：CNT30/540，690拉高，720边界。 EN: P2: CNT 30/540, 690 rise, 720 boundary. */
        arr = 799u; c1 = 720u; c3 = 690u; c4 = 30u; c6 = 540u;
    } else {                     /* ZH: F：41us拍；未鉴定不公告。 EN: F: 41 us tick; not announced (unqualified). */
        arr = 409u; c1 = 330u; c3 = 320u; c4 = 30u; c6 = 170u;
    }
    TIM1->CR1 = 0;
    TIM1->CR2 = 0;
    TIM1->DIER = 0;
    TIM1->CCER = 0;
    TIM1->CCMR1 = 0;
    TIM1->CCMR2 = 0;
    TIM1->CCMR3 = 0;
    TIM1->BDTR = 0;
    TIM1->PSC = 19;
    TIM1->ARR = arr;
    TIM1->RCR = 0;
    TIM1->CCR1 = c1;
    TIM1->CCR2 = 0;
    TIM1->CCR3 = c3;
    TIM1->CCR4 = c4;
    TIM1->CCR5 = 0;
    TIM1->CCR6 = c6;
    /* ZH: CH1 内部 PWM1 比较 -> CNT=CCR1 时 CC1IF（边界调度，不出引脚）。
     * EN: CH1: internal PWM1 compare -> CC1IF at CNT=CCR1 (boundary scheduler, no pin). */
    TIM1->CCMR1 = (6u << TIM_CCMR1_OC1M_Pos);
    /* ZH: CH3 强制无效 => OC3REF=0 XOR CC3NP=1 => 引脚高。CH4：TRGO2 的内部 PWM2 参考。
     * EN: CH3: force-inactive => OC3REF=0 XOR CC3NP=1 => pin high; CH4: PWM2 reference for TRGO2. */
    TIM1->CCMR2 = (4u << TIM_CCMR2_OC3M_Pos) | (7u << TIM_CCMR2_OC4M_Pos);
    /* ZH: CH6：TRGO2 的内部 PWM2 参考（CCMR3 的 OC6M 第12..14位）。
     * EN: CH6: PWM2 internal reference for TRGO2 (OC6M bits 12..14 in CCMR3). */
    TIM1->CCMR3 = (7u << TIM_CCMR3_OC6M_Pos);
    TIM1->CCER = TIM_CCER_CC3NE | TIM_CCER_CC3NP | TIM_CCER_CC4E | TIM_CCER_CC6E;
    TIM1->BDTR = TIM_BDTR_MOE;
    TIM1->EGR = TIM_EGR_UG;      /* ZH: 装载预分频；MMS2=0 -> 无 TRGO2 脉冲。 EN: load prescaler; MMS2=0 -> no TRGO2 pulses. */
    TIM1->SR = 0;
    TIM1->CNT = 0;
}

/* ------------------------------------------------------------------------- */
/* ZH: F04：准备（ACK 前）与提交（ACK 入队后）分开。 EN: F04: separate prepare (before ACK) and commit (after ACK was queued). */
/* ------------------------------------------------------------------------- */

int scan_prepare(uint8_t mode, uint32_t frame_ticks, uint8_t single, uint16_t sid)
{
    (void)sid;
    if (!s_initialized || mode < 1u || mode > 3u) return 0;

    scan_disarm();
    if (frame_ticks < SCAN_TICKS) frame_ticks = SCAN_TICKS;

    s_mode = mode;
    s_ticks_per_frame = frame_ticks;
    s_period_us = frame_ticks * (mode == 3u ? 41u : 80u);
    s_single = single ? 1u : 0u;
    s_t0 = 0u;
    s_next_tick = 1u;
    s_idle_left = 0u;
    s_complete_seq = 0u;
    s_block_seq[0] = s_block_seq[1] = 0u;
    s_block_t0[0] = s_block_t0[1] = 0u;
    s_consumed_seq = 0u;
    s_order_bad = 0u;
    s_single_ticks_done = 0u;
    s_single_deadline_us = 0u;

    if (scan_adc_channels(mode) != HAL_OK) { scan_disarm(); return 0; }
    scan_timer_load(mode);
    board_pb15_to_tim1_ch3n();   /* ZH: CC3NE=1+强制无效 => 定时器把 PB15 驱高。 EN: CC3NE=1 + force-inactive => timer drives PB15 high. */

    s_dma_armed = 1u;            /* ZH: 先标记再 Start_DMA，失败时也调 Stop_DMA。 EN: mark before Start_DMA so a failure still calls Stop_DMA. */
    if (HAL_ADC_Start_DMA(&hadc1, (uint32_t *)s_adc_dma, SCAN_DMA_WORDS) != HAL_OK) {
        scan_disarm();
        return 0;
    }
    /* ZH: 已武装，但 ACK 入队前不启 CNT。 EN: armed, but no CNT start until the ACK is queued. */
    return 1;
}

void scan_commit(void)
{
    uint32_t t0;
    if (!s_dma_armed) return;

    /* ZH: 首拍先预选并建立 8us，然后才启动定时器；这里是完整矩阵首拍的 t_us。
     * EN: First tick is preselected and established for 8 us before the timer starts.
     *     This is the t_us of the complete matrix's first tick. */
    t0 = board_now_us();
    s_t0 = t0;
    board_set_tick(0u);
    while ((uint32_t)(board_now_us() - t0) < 8u) { __NOP(); }

    /* ZH: 使能 CH3 PWM1（PB15 此刻拉低）、TRGO2 源、调度 IRQ 与计数器。
     * EN: Enable CH3 PWM1 (PB15 falls now), TRGO2 sources, scheduler IRQ and counter. */
    TIM1->CCMR2 = (uint16_t)((TIM1->CCMR2 & ~TIM_CCMR2_OC3M) |
                             (6u << TIM_CCMR2_OC3M_Pos)) | (7u << TIM_CCMR2_OC4M_Pos);
    TIM1->CR2 = (TIM1->CR2 & ~TIM_CR2_MMS2) | (12u << TIM_CR2_MMS2_Pos); /* ZH: 1100 组合。 EN: 1100 combined. */
    TIM1->DIER = TIM_DIER_CC1IE;
    TIM1->SR = 0;
    s_active = 1u;
    TIM1->CR1 = TIM_CR1_CEN;
}

/* ZH: 安全停止：停新触发 -> PB15 回 GPIO 高 -> 停 ADC/DMA 与定时器 -> 清行 -> POL 低。幂等（主上下文）。
 * EN: Safe stop: no new triggers -> PB15 back to GPIO high -> stop ADC/DMA and timer -> clear rows -> POL low. Idempotent (main context). */
void scan_disarm(void)
{
    if (!s_initialized) return;

    TIM1->CR2 &= ~TIM_CR2_MMS2;           /* ZH: 立即门控 TRGO2。 EN: gate TRGO2 immediately. */
    TIM1->DIER = 0;
    board_pb15_gpio_high();               /* ZH: 在 AF->GPIO 切换前先锁存 ODR=1。 EN: ODR=1 latched before AF->GPIO switch. */
    if (s_dma_armed) {
        (void)HAL_ADC_Stop_DMA(&hadc1);
        s_dma_armed = 0u;
    }
    TIM1->CCER = 0;
    TIM1->BDTR &= ~TIM_BDTR_MOE;
    TIM1->CR1 &= ~TIM_CR1_CEN;
    board_rows_clear();
    board_set_polarity(0);
    GPIOD->BSRR = (1u << (L1_POL_PIN + 16u));

    s_active = 0u;
    s_next_tick = 0u;
    s_idle_left = 0u;
    s_complete_seq = 0u;
    s_block_seq[0] = s_block_seq[1] = 0u;
    s_block_t0[0] = s_block_t0[1] = 0u;
    s_consumed_seq = 0u;
    s_order_bad = 0u;
    s_single_ticks_done = 0u;
    s_single_deadline_us = 0u;
    TIM1->SR = 0;
}

/* ZH: CNT=720(B/P2) 或 330(F) 的边界事件：只切换前端到下一拍或空闲周期。PB15 在这些点是高（CCR3<CCR1）。
 * EN: Boundary event at CNT=720 (B/P2) or 330 (F). Just switch the front end for the next tick or idle cycle. PB15 is high at these points (CCR3 < CCR1). */
void scan_tim1_cc_isr(void)
{
    uint32_t nxt;
    if ((TIM1->SR & TIM_SR_CC1IF) == 0u) return;
    TIM1->SR = (uint32_t)~TIM_SR_CC1IF;
    if (!s_active) return;

    nxt = s_next_tick;
    if (nxt < SCAN_TICKS) {
        board_set_tick((uint8_t)nxt);
        s_next_tick = nxt + 1u;
        return;
    }

    /* ZH: 第24拍结束：计划内的转换已全部触发。 EN: End of the 24th tick: all planned conversions have been triggered. */
    if (s_single) {
        /* ZH: PB15 保持高（CH3 强制无效），并停止定时器触发。最后一个 DMA 完成回调仍可在本边界
         *     之前或之后到达；到达后把块交给 fw_core_slot，单次会话结束。
         * EN: PB15 stays high (CH3 force-inactive); stop timer triggering. The last DMA
         *     completion callback can still be early or late relative to this boundary;
         *     after it arrives the block is handed to fw_core_slot and the session ends. */
        TIM1->CR2 &= ~TIM_CR2_MMS2;
        TIM1->CCMR2 = (uint16_t)((TIM1->CCMR2 & ~TIM_CCMR2_OC3M) |
                                 (4u << TIM_CCMR2_OC3M_Pos));
        board_rows_clear();
        board_set_polarity(0);
        TIM1->CR1 &= ~TIM_CR1_CEN;
        TIM1->DIER = 0;
        s_active = 0u;
        s_next_tick = SCAN_TICKS;
        s_single_ticks_done = 1u;
        s_single_deadline_us = board_now_us() + SCAN_SINGLE_GRACE_US;
        return;
    }

    if (s_ticks_per_frame > SCAN_TICKS) {
        if (s_idle_left > 1u) {
            s_idle_left--;
            return;                                   /* ZH: 还有空闲周期。 EN: another idle cycle stays. */
        }
        if (s_idle_left == 1u) {
            s_idle_left = 0u;
            board_set_tick(0u);                       /* ZH: 开始下一帧。 EN: begin next frame. */
            TIM1->CCMR2 = (uint16_t)((TIM1->CCMR2 & ~TIM_CCMR2_OC3M) |
                                     (6u << TIM_CCMR2_OC3M_Pos));
            TIM1->CR2 = (TIM1->CR2 & ~TIM_CR2_MMS2) | (12u << TIM_CR2_MMS2_Pos);
            s_next_tick = 1u;
            return;
        }
        /* ZH: 进入首个空闲周期：清行/POL，PB15 强制高，无 TRGO2。
         * EN: enter the first idle cycle: rows/POL cleared, PB15 forced high, no TRGO2. */
        s_idle_left = s_ticks_per_frame - SCAN_TICKS;
        board_rows_clear();
        board_set_polarity(0);
        TIM1->CCMR2 = (uint16_t)((TIM1->CCMR2 & ~TIM_CCMR2_OC3M) |
                                 (4u << TIM_CCMR2_OC3M_Pos));
        TIM1->CR2 &= ~TIM_CR2_MMS2;
        return;
    }

    /* ZH: N==24：紧接下一帧，在本边界重配 tick0。 EN: N == 24: back-to-back next frame, reconfigure tick 0 at this boundary. */
    board_set_tick(0u);
    TIM1->CCMR2 = (uint16_t)((TIM1->CCMR2 & ~TIM_CCMR2_OC3M) |
                             (6u << TIM_CCMR2_OC3M_Pos));
    TIM1->CR2 = (TIM1->CR2 & ~TIM_CR2_MMS2) | (12u << TIM_CR2_MMS2_Pos);
    s_next_tick = 1u;
}

void scan_dma_stream0_isr(void)
{
    HAL_DMA_IRQHandler(&hdma_adc1);
}

int scan_is_armed(void) { return s_active ? 1 : 0; }

/* ZH: 10Hz 及更低会在帧后有长空闲隙。仅当定时器处于该隙且还剩至少 min_us 时返回真；
 *     调用方才可跑阻塞的 ADC3 poll（约50us）。24tick 紧帧中从不返回真。
 * EN: The 10 Hz and lower sessions have a long post-frame idle gap. Return true only
 *     while the timer is in that gap with at least min_us still to go; the caller then may
 *     run the blocking ADC3 poll (about 50 us). Never true in a 24-tick tight frame. */
int scan_temp_window_available(uint32_t min_us)
{
    uint32_t tick_us, remain_us;
    if (!s_active || s_single) return 0;
    if (s_next_tick != SCAN_TICKS || s_idle_left == 0u || s_ticks_per_frame == 0u) return 0;
    tick_us = s_period_us / s_ticks_per_frame;
    remain_us = (uint32_t)((uint64_t)s_idle_left * (uint64_t)tick_us);
    return (remain_us >= min_us) ? 1 : 0;
}

int scan_take_adc_errors(uint32_t *overrun_count, uint32_t *dma_err_count)
{
    int any = 0;
    if (ADC1->ISR & ADC_ISR_OVR) {
        ADC1->ISR = ADC_ISR_OVR;      /* ZH: rc_w0：清溢出。 EN: rc_w0: clear overflow. */
        s_overrun_count++;
        any = 1;
    }
    if (s_dma_err_count != 0u) any = 1;
    if (overrun_count) *overrun_count = s_overrun_count;
    if (dma_err_count) *dma_err_count = s_dma_err_count;
    s_overrun_count = 0u;
    s_dma_err_count = 0u;
    return any;
}

/* ------------------------------------------------------------------------- */
/* ZH: F03：交 R16 前快照并检查所有权/代次。 EN: F03: snapshot + ownership/generation checks before handing data to R16. */
/* ------------------------------------------------------------------------- */

/* ZH: NDTR 是循环 DMA 的剩余长度。换算成当前字位置，以判断候选块是否正在被写。
 *     NDTR=0 是块1刚完成的瞬间：当作位置0（DMA 将开始写块0）-> 块1仍可安全快照。
 * EN: NDTR gives the remaining length of the circular DMA. Convert it to the current
 *     word position so we can tell whether a candidate block is being written now.
 *     An NDTR of 0 is the instant after block 1 completed: treat it as position 0
 *     (the DMA will start writing block 0) -> block 1 is still safe to snapshot. */
static int scan_dma_position(uint32_t *pos)
{
    uint32_t ndtr = ((DMA_Stream_TypeDef *)hdma_adc1.Instance)->NDTR;
    if (ndtr > SCAN_DMA_WORDS) return 0;
    *pos = (ndtr == 0u) ? 0u : (SCAN_DMA_WORDS - ndtr);
    return 1;
}

static int scan_block_owned(unsigned block, uint32_t seq)
{
    uint32_t pos;
    if (!s_dma_armed || s_order_bad) return 0;
    if (block > 1u || s_block_seq[block] != seq) return 0;
    if (!scan_dma_position(&pos)) return 0;
    /* ZH: 候选块等于 DMA 当前写块 -> 不归我们。 EN: candidate block equals the block the DMA is currently writing -> not ours. */
    if ((pos < SCAN_SAMPLES_PER_FRAME) == (block == 0u)) return 0;
    return 1;
}

/* ZH: 每个未消费的已计划序号都记作无效帧（data_seq 前进、invalid_frame++），让缺口可见。
 *     单次模式下 fw_core_slot 的 invalid 路径会立即释放；调用方仍发 fw_core_fault，
 *     让失败可观察（state=FAULT、fault 置位、owner 释放）。
 * EN: Count every outstanding planned sequence as an invalid frame (data_seq advances and
 *     invalid_frame++), so the gap is visible. For single, fw_core_slot's invalid path
 *     releases immediately; the caller still calls fw_core_fault to make the failure
 *     observable (state=FAULT, fault set, owner released). */
static void scan_discard_outstanding(uint32_t now_us)
{
    uint32_t seq, end = s_complete_seq;
    uint32_t base = s_t0;
    uint32_t per = s_period_us;
    for (seq = s_consumed_seq + 1u; seq <= end; ++seq) {
        uint32_t t = base + (uint32_t)((uint64_t)(seq - 1u) * (uint64_t)per);
        fw_core_slot(&g_core, NULL, t, 0, now_us);
        if (!fw_core_owner_is_active(&g_core)) break;
    }
}

/* ZH: 主上下文：先查错，再按完成序号消费完整块。块被覆盖或所有权改变的序号绝不换算：
 *     所有未消费槽标无效，会话转 FAULT。
 * EN: Main context: errors first, then consume complete blocks in completion-sequence
 *     order. A sequence whose block was overwritten or whose ownership changed is never
 *     converted: all outstanding slots are marked invalid and the session goes to FAULT. */
void scan_service(uint32_t now_us)
{
    uint32_t ov = 0u, dm = 0u;
    int was_active = fw_core_owner_is_active(&g_core);

    if (scan_take_adc_errors(&ov, &dm)) {
        if (ov) g_core.adc_overrun += ov;
        if (was_active) {
            scan_discard_outstanding(now_us);
            fw_core_fault(&g_core, FW_FAULT_ADC_DMA, now_us);
        }
        return;
    }
    if (!was_active) return;

    while (s_complete_seq > s_consumed_seq) {
        uint32_t seq = s_consumed_seq + 1u;
        unsigned block = (unsigned)((seq - 1u) & 1u);
        uint16_t snapshot[SCAN_SAMPLES_PER_FRAME];
        uint16_t codes[FW_L1_POINTS];
        const uint16_t *raw;
        r16_analog_t ana;
        uint32_t t0;
        unsigned row, col;

        if (!scan_block_owned(block, seq)) {
            scan_discard_outstanding(now_us);
            fw_core_fault(&g_core, FW_FAULT_BACKLOG, now_us);
            return;
        }

        memcpy(snapshot, &s_adc_dma[block * SCAN_SAMPLES_PER_FRAME], sizeof(snapshot));

        /* ZH: 复制后的所有权检查：序号必须未变，DMA 也不得已进入本块（否则快照会是混合帧）。
         * EN: Ownership check AFTER the copy: sequence must be unchanged and DMA must not
         *     have advanced into this block (would make the snapshot a mixed frame). */
        if (!scan_block_owned(block, seq)) {
            scan_discard_outstanding(now_us);
            fw_core_fault(&g_core, FW_FAULT_BACKLOG, now_us);
            return;
        }
        /* ZH: 复制期间到达的错误同样使本快照无效。 EN: An error that arrived during the copy invalidates this snapshot too. */
        if (scan_take_adc_errors(&ov, &dm)) {
            if (ov) g_core.adc_overrun += ov;
            scan_discard_outstanding(now_us);
            fw_core_fault(&g_core, FW_FAULT_ADC_DMA, now_us);
            return;
        }

        raw = snapshot;
        r16_analog_default(&ana, s_mode);
        for (row = 0; row < FW_L1_ROWS; ++row) {
            unsigned plus_base = (row * 2u) * 24u;
            unsigned minus_base = (row * 2u + 1u) * 24u;
            for (col = 0; col < FW_L1_COLS; ++col) {
                r16_point_samples_t ps;
                ps.plus_early  = raw[plus_base + col];
                ps.plus_late   = raw[plus_base + 12u + col];
                ps.minus_early = raw[minus_base + col];
                ps.minus_late  = raw[minus_base + 12u + col];
                codes[row * FW_L1_COLS + col] = r16_code_from_point(&ps, &ana);
            }
        }
        t0 = s_block_t0[block];
        s_consumed_seq = seq;                  /* ZH: 在 fw_core_slot 前设（single 可能 disarm）。 EN: before fw_core_slot (single may disarm). */
        fw_core_slot(&g_core, codes, t0, 1, now_us);
        if (!fw_core_owner_is_active(&g_core)) return;
    }

    /* ZH: F04：第24拍边界不代表最后数据已到。若单次完成回调丢失，给短暂宽限后报 ADC/DMA 故障，
     *     而不是静默挂死（也不是接受混合/旧块）。
     * EN: F04: the 24th boundary is not proof that the last data arrived. If the single
     *     completion callback is lost, give a short grace period then report ADC/DMA fault
     *     instead of silently hanging (and instead of accepting a mixed/old block). */
    if (s_single && s_single_ticks_done && s_complete_seq == s_consumed_seq) {
        if ((int32_t)(now_us - s_single_deadline_us) >= 0) {
            fw_core_fault(&g_core, FW_FAULT_ADC_DMA, now_us);
        }
    }
}