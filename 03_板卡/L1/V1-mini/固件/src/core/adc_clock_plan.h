#ifndef L1_ADC_CLOCK_PLAN_H
#define L1_ADC_CLOCK_PLAN_H
#include <stdint.h>

/* F02: STM32H743 ADC analog divider differs between Rev Y and Rev V.
 * Rev Y: PLL3_R=30 -> 16 MHz kernel, no analog divider -> 16 MHz effective.
 * Rev V: PLL3_R=15 -> 32 MHz kernel, analog divider /2 -> 16 MHz effective.
 * Unknown revision: no qualified clock plan -> caller must withhold capabilities.
 * These pure functions are used by target/clock.c and host tests. */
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
/* H7 ADC analog clock ceiling and the Rev V BOOST field derived in HAL
 * ADC_ConfigureBoostMode: effective 16 MHz -> BOOST=ADC_CR_BOOST_1 (range <=25 MHz). */
#endif
