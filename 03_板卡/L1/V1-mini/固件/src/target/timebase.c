#include "timebase.h"
#include "stm32h7xx_hal.h"

/* ZH: TIM2 在 APB1。PCLK1=100 MHz，APB1 预分频 /2 -> TIM2 内核 200 MHz，PSC=199 -> 1 MHz。
 *     32 位递增计数器，约 4295 s 回绕；全工程用 uint32 差值算术处理回绕。
 * EN: TIM2 on APB1. PCLK1=100 MHz, APB1 prescaler=/2 -> TIM2 kernel 200 MHz. PSC=199 -> 1 MHz.
 *     32-bit up-counter, wraps after ~4295 s (uint32 wrap arithmetic is used everywhere). */
void timebase_init(void)
{
    __HAL_RCC_TIM2_CLK_ENABLE();
    TIM2->CR1 = 0;
    TIM2->PSC = (200u - 1u);
    TIM2->ARR = 0xFFFFFFFFu;
    TIM2->CNT = 0;
    TIM2->EGR = TIM_EGR_UG;
    TIM2->SR = 0;
    TIM2->CR1 = TIM_CR1_CEN;
    (void)TIM2->CNT;
}

uint32_t board_now_us(void)
{
    return (uint32_t)TIM2->CNT;
}

void delay_us(uint32_t us)
{
    uint32_t t0 = board_now_us();
    while ((uint32_t)(board_now_us() - t0) < us) { __NOP(); }
}
