#include "stm32h7xx_hal.h"
#include "scan.h"
#include "board_pins.h"

void SysTick_Handler(void)
{
    HAL_IncTick();
}

void TIM1_CC_IRQHandler(void)
{
    scan_tim1_cc_isr();
}

void DMA1_Stream0_IRQHandler(void)
{
    scan_dma_stream0_isr();
}

/* ZH: 最后兜底安全态：停 TIM1/DMA 触发，把 PB15 交还 GPIO 并置高。
 *     IWDG 继续运行并将在约 250 ms 后复位 MCU（随后重新进入 board_early_safe_state）。
 * EN: Last-resort safe state: stop timer/DMA triggers and give PB15 back to GPIO high.
 *     IWDG is left running and will reset the MCU (which re-enters board_early_safe_state). */
void HardFault_Handler(void)
{
    TIM1->CR2 &= ~TIM_CR2_MMS2;
    TIM1->CCER = 0;
    TIM1->BDTR &= ~TIM_BDTR_MOE;
    TIM1->CR1 &= ~TIM_CR1_CEN;
    board_pb15_gpio_high();
    board_rows_clear();
    board_set_polarity(0);
    GPIOD->BSRR = (1u << (L1_POL_PIN + 16u));
    for (;;) { __NOP(); }
}
