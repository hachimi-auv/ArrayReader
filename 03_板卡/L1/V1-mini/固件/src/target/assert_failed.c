/* ZH: F01 调试构建钩子：定义 -DUSE_FULL_ASSERT 时，HAL assert_param() 在 API 参数非法
 *     （例如用普通数字而不是 HAL ADC_REGULAR_RANK_* 常量作 Rank）时调用本函数。
 *     发布构建中的 assert_param 不生效（编译为空操作）。
 * EN: F01 debug-build hook: with -DUSE_FULL_ASSERT the HAL assert_param() calls this
 *     function for an invalid API parameter (e.g. a numeric rank instead of a
 *     HAL ADC_REGULAR_RANK_* constant). Release builds compile assert_param() out. */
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
