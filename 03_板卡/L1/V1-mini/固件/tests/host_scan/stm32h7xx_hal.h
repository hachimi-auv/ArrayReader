/* ZH: src/target/scan.c 所用 HAL 小接口的仅主机 stub。不是固件。寄存器模型测试用它在 PC 上
 *     编译 scan.c，并注入 DMA 完成、NDTR 进度、ADC 过载和 START/STOP 竞争。
 *     Rank/channel 数值镜像 STM32H7 HAL 1.11.7（见 adc_probe.json）；期望顺序由
 *     tests/test_scan_flow.c 断言。
 * EN: Host-only stub of the small HAL surface used by src/target/scan.c. NOT firmware.
 *     Register-model tests compile scan.c against this file to inject DMA completions,
 *     NDTR progress, ADC overruns and START/STOP races on a PC. Rank/channel numeric
 *     values mirror STM32H7 HAL 1.11.7 (see adc_probe.json); the expected order is
 *     asserted by tests/test_scan_flow.c. */
#ifndef HOST_STUB_STM32H7XX_HAL_H
#define HOST_STUB_STM32H7XX_HAL_H
#include <stdint.h>

typedef enum { HAL_OK = 0, HAL_ERROR = 1, HAL_BUSY = 2, HAL_TIMEOUT = 3 } HAL_StatusTypeDef;

typedef struct { volatile uint32_t ISR; } ADC_TypeDef;
typedef struct {
    volatile uint32_t CR1, CR2, SR, DIER, EGR, CCMR1, CCMR2, CCMR3, CCER;
    volatile uint32_t CNT, PSC, ARR, RCR, CCR1, CCR2, CCR3, CCR4, CCR5, CCR6, BDTR;
} TIM_TypeDef;
typedef struct { volatile uint32_t BSRR; } GPIO_TypeDef;
typedef struct { volatile uint32_t NDTR; } DMA_Stream_TypeDef;

typedef struct {
    uint32_t ClockPrescaler, Resolution, ScanConvMode, EOCSelection, LowPowerAutoWait;
    uint32_t ContinuousConvMode, NbrOfConversion, DiscontinuousConvMode, NbrOfDiscConversion;
    uint32_t ExternalTrigConv, ExternalTrigConvEdge, ConversionDataManagement, Overrun;
    uint32_t LeftBitShift, OversamplingMode;
} ADC_InitTypeDef;
typedef struct {
    uint32_t Channel, Rank, SamplingTime, SingleDiff, OffsetNumber, Offset, OffsetRightShift;
} ADC_ChannelConfTypeDef;
typedef struct {
    uint32_t Request, Direction, PeriphInc, MemInc, PeriphDataAlignment, MemDataAlignment;
    uint32_t Mode, Priority, FIFOMode, FIFOThreshold, MemBurst, PeriphBurst;
} DMA_InitTypeDef;
typedef struct { DMA_Stream_TypeDef *Instance; DMA_InitTypeDef Init; } DMA_HandleTypeDef;
typedef struct { ADC_TypeDef *Instance; ADC_InitTypeDef Init; DMA_HandleTypeDef *DMA_Handle; } ADC_HandleTypeDef;

extern TIM_TypeDef host_tim1;
extern ADC_TypeDef host_adc1;
extern ADC_TypeDef host_adc3;
extern uint16_t host_vrefint_cal, host_ts_cal1, host_ts_cal2;
extern DMA_Stream_TypeDef host_dma1_stream0;
extern GPIO_TypeDef host_gpiod;
extern uint32_t host_now;                 /* ZH: 测试控制的微秒 tick。 EN: test-controlled microsecond tick. */
#define host_dma_ndtr host_dma1_stream0.NDTR  /* ZH: 模拟循环 DMA 剩余计数。 EN: simulated circular DMA remaining count. */

/* ZH: tests/test_scan_flow.c 观察的测量/注入接口。 EN: instrumentation observed by tests/test_scan_flow.c. */
extern int host_hal_adc_init_calls, host_hal_adc_config_calls, host_hal_dma_init_calls;
extern int host_hal_start_dma_calls, host_hal_stop_dma_calls;
extern int host_hal_dma_start_result, host_hal_adc_init_result, host_hal_dma_init_result;
extern int host_hal_config_result;
extern uint32_t host_hal_ranks[256], host_hal_channels[256], host_hal_sampling[256];
extern uint32_t *host_hal_dma_dst;
extern uint32_t host_hal_dma_len;

#define TIM1 (&host_tim1)
#define ADC1 (&host_adc1)
#define ADC3 (&host_adc3)
#define VREFINT_CAL_ADDR (&host_vrefint_cal)
#define TEMPSENSOR_CAL1_ADDR (&host_ts_cal1)
#define TEMPSENSOR_CAL2_ADDR (&host_ts_cal2)
#define DMA1_Stream0 (&host_dma1_stream0)
#define GPIOD (&host_gpiod)

#define DMA1_Stream0_IRQn 11
#define TIM1_CC_IRQn 12
#define __HAL_RCC_TIM1_CLK_ENABLE() ((void)0)
#define __HAL_RCC_ADC12_CLK_ENABLE() ((void)0)
#define __HAL_RCC_DMA1_CLK_ENABLE() ((void)0)
#define __HAL_RCC_ADC3_CLK_ENABLE() ((void)0)
#define __NOP() (host_now++)
#define __HAL_LINKDMA(__HANDLE__, __FIELD__, __DMA_HANDLE__) ((__HANDLE__)->__FIELD__ = &(__DMA_HANDLE__))

#define TIM_CCMR1_OC1M_Pos 4u
#define TIM_CCMR2_OC3M_Pos 4u
#define TIM_CCMR2_OC4M_Pos 12u
#define TIM_CCMR3_OC6M_Pos 12u
#define TIM_CCMR2_OC3M (0x7u << TIM_CCMR2_OC3M_Pos)
#define TIM_CR2_MMS2 (0x7u << TIM_CR2_MMS2_Pos)
#define TIM_CR2_MMS2_Pos 4u
#define TIM_EGR_UG 1u
#define TIM_CCER_CC3NE 0x400u
#define TIM_CCER_CC3NP 0x200u
#define TIM_CCER_CC4E 0x1000u
#define TIM_CCER_CC6E 0x4000u
#define TIM_BDTR_MOE 0x8000u
#define TIM_SR_CC1IF 0x2u
#define TIM_DIER_CC1IE 0x2u
#define TIM_CR1_CEN 1u
#define ADC_ISR_OVR 1u

#define DISABLE 0u
#define ENABLE 1u

/* ZH: STM32H7 HAL 1.11.7 的实际 regular-rank 编码（高位为 SQR 选择器）。
 * EN: actual STM32H7 HAL 1.11.7 regular-rank encodings (high bits = SQR selector). */
#define ADC_REGULAR_RANK_1 6u
#define ADC_REGULAR_RANK_2 12u
#define ADC_REGULAR_RANK_3 18u
#define ADC_REGULAR_RANK_4 24u
#define ADC_REGULAR_RANK_5 256u
#define ADC_REGULAR_RANK_6 262u
#define ADC_REGULAR_RANK_7 268u
#define ADC_REGULAR_RANK_8 274u
#define ADC_REGULAR_RANK_9 280u
#define ADC_REGULAR_RANK_10 512u
#define ADC_REGULAR_RANK_11 518u
#define ADC_REGULAR_RANK_12 524u

/* ZH: HAL 头文件的实际 ADC_CHANNEL_* 编码（通道+采样配置位）。
 * EN: actual ADC_CHANNEL_* encodings (channel + sampling config bits) from HAL header. */
#define ADC_CHANNEL_18 1266941952u
#define ADC_CHANNEL_3 210763784u
#define ADC_CHANNEL_7 491782272u
#define ADC_CHANNEL_19 1337458688u
#define ADC_CHANNEL_4 281018384u
#define ADC_CHANNEL_8 562036992u
#define ADC_CHANNEL_9 632291840u
#define ADC_CHANNEL_5 351272992u
#define ADC_CHANNEL_17 1196556288u
#define ADC_CHANNEL_15 1055948800u
#define ADC_CHANNEL_14 985677824u
#define ADC_CHANNEL_16 1126236160u
#define ADC_CHANNEL_VREFINT 3484942336u
#define ADC_CHANNEL_TEMPSENSOR 3414425600u

#define ADC_SAMPLETIME_16CYCLES_5 0x51u
#define ADC_SAMPLETIME_8CYCLES_5 0x31u
#define ADC_SAMPLETIME_387CYCLES_5 0x71u
#define ADC_SINGLE_ENDED 0u
#define ADC_OFFSET_NONE 0u
#define ADC_CLOCK_ASYNC_DIV1 0u
#define ADC_RESOLUTION_16B 0u
#define ADC_SCAN_ENABLE 0u
#define ADC_EOC_SINGLE_CONV 0u
#define ADC_EXTERNALTRIG_T1_TRGO2 0u
#define ADC_EXTERNALTRIGCONVEDGE_RISING 0u
#define ADC_CONVERSIONDATA_DMA_CIRCULAR 0u
#define ADC_OVR_DATA_OVERWRITTEN 0u
#define ADC_LEFTBITSHIFT_NONE 0u
#define ADC_CONVERSIONDATA_DR 0u
#define ADC_EOC_SEQ_CONV 0u
#define ADC_CALIB_OFFSET 0u
#define ADC_EXTERNALTRIGCONVEDGE_NONE 0u
#define ADC_SOFTWARE_START 0u

#define DMA_REQUEST_ADC1 0u
#define DMA_PERIPH_TO_MEMORY 0u
#define DMA_PINC_DISABLE 0u
#define DMA_MINC_ENABLE 1u
#define DMA_PDATAALIGN_HALFWORD 0u
#define DMA_MDATAALIGN_HALFWORD 0u
#define DMA_CIRCULAR 0u
#define DMA_PRIORITY_HIGH 0u
#define DMA_FIFOMODE_ENABLE 0u
#define DMA_FIFO_THRESHOLD_HALFFULL 0u
#define DMA_MBURST_SINGLE 0u
#define DMA_PBURST_SINGLE 0u

HAL_StatusTypeDef HAL_ADC_Init(ADC_HandleTypeDef *h);
HAL_StatusTypeDef HAL_ADC_ConfigChannel(ADC_HandleTypeDef *h, ADC_ChannelConfTypeDef *c);
HAL_StatusTypeDef HAL_ADCEx_Calibration_Start(ADC_HandleTypeDef *h, uint32_t mode, uint32_t sd);
HAL_StatusTypeDef HAL_ADC_Start_DMA(ADC_HandleTypeDef *h, uint32_t *dst, uint32_t len);
HAL_StatusTypeDef HAL_ADC_Stop_DMA(ADC_HandleTypeDef *h);
HAL_StatusTypeDef HAL_ADC_Start(ADC_HandleTypeDef *h);
HAL_StatusTypeDef HAL_ADC_PollForConversion(ADC_HandleTypeDef *h, uint32_t timeout);
uint32_t HAL_ADC_GetValue(ADC_HandleTypeDef *h);
HAL_StatusTypeDef HAL_ADC_Stop(ADC_HandleTypeDef *h);
HAL_StatusTypeDef HAL_DMA_Init(DMA_HandleTypeDef *h);
void HAL_DMA_IRQHandler(DMA_HandleTypeDef *h);
void HAL_NVIC_SetPriority(int irq, uint32_t pre, uint32_t sub);
void HAL_NVIC_EnableIRQ(int irq);
#endif