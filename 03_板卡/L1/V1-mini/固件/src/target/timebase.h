#ifndef L1_TIMEBASE_H
#define L1_TIMEBASE_H
#include <stdint.h>
void timebase_init(void);          /* ZH: TIM2 自由运行 1 MHz -> board_now_us()。 EN: TIM2 free-running 1 MHz -> board_now_us(). */
uint32_t board_now_us(void);
void delay_us(uint32_t us);
#endif
