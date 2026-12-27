#ifndef L1_ADC_CLOCK_PLAN_H
#define L1_ADC_CLOCK_PLAN_H
#include <stdint.h>

/* ZH: F02：STM32H743 的 ADC 模拟分频随硅版本不同：Rev Y 的 PLL3_R=30 得 16 MHz 内核、无模拟分频，
 *     有效 16 MHz；Rev V 的 PLL3_R=15 得 32 MHz 内核、模拟 /2，有效仍为 16 MHz。未知修订没有经过
 *     鉴定的时钟方案，调用方必须收回扫描能力。这些纯函数由 target/clock.c 和主机测试共用。
 * EN: F02: the STM32H743 ADC analog divider depends on the silicon revision. Rev Y: PLL3_R=30
 *     gives a 16 MHz kernel with no analog divider (16 MHz effective); Rev V: PLL3_R=15 gives a
 *     32 MHz kernel with the analog divider /2 (16 MHz effective). An unknown revision has no
 *     qualified clock plan, so the caller must withhold capabilities. These pure functions are
 *     shared by target/clock.c and host tests. */
#define ADC_CLOCK_REV_Y 0x1003u
#define ADC_CLOCK_REV_V 0x2003u

static inline uint32_t adc_pll3r_div_for_rev(uint32_t rev)
{
    return (rev == ADC_CLOCK_REV_V) ? 15u : 30u;
}
static inline int adc_rev_clock_supported(uint32_t rev)
{
    return (rev == ADC_CLOCK_REV_Y || rev == ADC_CLOCK_REV_V) ? 1 : 0;
}
static inline uint32_t adc_effective_hz_for_rev(uint32_t rev, uint32_t kernel_hz)
{
    if (rev == ADC_CLOCK_REV_Y) return kernel_hz;
    if (rev == ADC_CLOCK_REV_V) return kernel_hz / 2u;
    return 0u;
}
/* ZH: 依据 HAL 的 ADC_ConfigureBoostMode：有效 16 MHz 落入 <=25 MHz 区间，BOOST=ADC_CR_BOOST_1；
 *     这是由配置路径推导的设置，不是实板读回值。
 * EN: From HAL ADC_ConfigureBoostMode: 16 MHz effective is in the <=25 MHz range, so
 *     BOOST=ADC_CR_BOOST_1. This is derived from the configuration path, not a board readback. */
#endif
