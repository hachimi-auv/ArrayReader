#include "stm32h7xx_hal.h"
#include <string.h>

TIM_TypeDef host_tim1;
ADC_TypeDef host_adc1;
ADC_TypeDef host_adc3;
uint16_t host_vrefint_cal = 16000u, host_ts_cal1 = 18000u, host_ts_cal2 = 22000u;
DMA_Stream_TypeDef host_dma1_stream0;
GPIO_TypeDef host_gpiod;
uint32_t host_now = 0u;

/* ZH: test_scan_flow.c 读取的测量/注入接口。 EN: instrumentation read by test_scan_flow.c. */
int host_hal_adc_init_calls = 0;
int host_hal_adc_config_calls = 0;
int host_hal_dma_init_calls = 0;
int host_hal_start_dma_calls = 0;
int host_hal_stop_dma_calls = 0;
int host_hal_dma_start_result = HAL_OK;
int host_hal_adc_init_result = HAL_OK;
int host_hal_dma_init_result = HAL_OK;
int host_hal_config_result = HAL_OK;
uint32_t host_hal_ranks[256];
uint32_t host_hal_channels[256];
uint32_t host_hal_sampling[256];
uint32_t *host_hal_dma_dst = 0;
uint32_t host_hal_dma_len = 0;

HAL_StatusTypeDef HAL_ADC_Init(ADC_HandleTypeDef *h) { (void)h; host_hal_adc_init_calls++; return (HAL_StatusTypeDef)host_hal_adc_init_result; }
HAL_StatusTypeDef HAL_ADC_ConfigChannel(ADC_HandleTypeDef *h, ADC_ChannelConfTypeDef *c)
{
    int i = host_hal_adc_config_calls;
    (void)h;
    if (i < 256) { host_hal_ranks[i]=c->Rank; host_hal_channels[i]=c->Channel; host_hal_sampling[i]=c->SamplingTime; }
    host_hal_adc_config_calls++;
    return (HAL_StatusTypeDef)host_hal_config_result;
}
HAL_StatusTypeDef HAL_ADCEx_Calibration_Start(ADC_HandleTypeDef *h, uint32_t mode, uint32_t sd) { (void)h;(void)mode;(void)sd; return HAL_OK; }
HAL_StatusTypeDef HAL_ADC_Start_DMA(ADC_HandleTypeDef *h, uint32_t *dst, uint32_t len)
{
    (void)h;
    host_hal_start_dma_calls++;
    if (host_hal_dma_start_result != HAL_OK) return (HAL_StatusTypeDef)host_hal_dma_start_result;
    host_hal_dma_dst = dst; host_hal_dma_len = len; host_dma_ndtr = len;
    return HAL_OK;
}
HAL_StatusTypeDef HAL_ADC_Stop_DMA(ADC_HandleTypeDef *h) { (void)h; host_hal_stop_dma_calls++; return HAL_OK; }
HAL_StatusTypeDef HAL_DMA_Init(DMA_HandleTypeDef *h) { (void)h; host_hal_dma_init_calls++; return (HAL_StatusTypeDef)host_hal_dma_init_result; }
void HAL_DMA_IRQHandler(DMA_HandleTypeDef *h) { (void)h; }
void HAL_NVIC_SetPriority(int irq, uint32_t pre, uint32_t sub) { (void)irq;(void)pre;(void)sub; }
void HAL_NVIC_EnableIRQ(int irq) { (void)irq; }
HAL_StatusTypeDef HAL_ADC_Start(ADC_HandleTypeDef *h) { (void)h; return HAL_OK; }
HAL_StatusTypeDef HAL_ADC_PollForConversion(ADC_HandleTypeDef *h, uint32_t timeout) { (void)h; (void)timeout; return HAL_OK; }
uint32_t HAL_ADC_GetValue(ADC_HandleTypeDef *h) { (void)h; return 0u; }
HAL_StatusTypeDef HAL_ADC_Stop(ADC_HandleTypeDef *h) { (void)h; return HAL_OK; }