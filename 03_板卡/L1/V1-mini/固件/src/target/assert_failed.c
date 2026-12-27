/* F01 debug build hook: with -DUSE_FULL_ASSERT the HAL assert_param() calls this
 * function for an invalid API parameter (e.g. a numeric rank instead of a
 * HAL ADC_REGULAR_RANK_* constant).  Release builds define no assert_param. */
#include "stm32h7xx_hal.h"
#include "board_pins.h"

#ifdef USE_FULL_ASSERT
void assert_failed(uint8_t *file, uint32_t line)
{
    (void)file; (void)line;
    __disable_irq();
    board_pb15_gpio_high();
    board_rows_clear();
    board_set_polarity(0);
    for (;;) { __NOP(); }
}
#endif
