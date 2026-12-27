#include "timebase.h"
#include "stm32h7xx_hal.h"

/* TIM2 on APB1. PCLK1=100MHz, APB1 prescaler=/2 -> TIM2 kernel = 200MHz. PSC=199 -> 1MHz.
 * 32-bit up-counter, wraps after ~4295 s (uint32 wrap arithmetic is used everywhere). */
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
