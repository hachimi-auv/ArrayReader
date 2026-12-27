#ifndef L1_CLOCK_H
#define L1_CLOCK_H
#include <stdint.h>
#include "adc_clock_plan.h"

#define BOARD_REV_ID_Y ADC_CLOCK_REV_Y
#define BOARD_REV_ID_V ADC_CLOCK_REV_V

int clock_init(void);           /* 0 = success */
void board_read_uid(uint8_t uid[12]);
uint32_t board_rand32(void);    /* HWRNG; 0 means unavailable */

/* F02: DBGMCU_IDCODE.REV_ID and the ADC analog clock facts derived from it.
 * Rev Y: PLL3_R=30 -> ADC kernel 16 MHz, no analog /2 -> effective 16 MHz.
 * Rev V: PLL3_R=15 -> ADC kernel 32 MHz, analog /2 -> effective 16 MHz.
 * Any other revision is not qualified -> board_rev_supported()==0 and START is
 * rejected as NOT_READY (the scanner capability is withheld). */
uint32_t board_rev_id(void);
int board_rev_supported(void);
uint32_t board_pll3r_div(void);       /* 30 (Y) / 15 (V) / 30 (unknown fallback) */
uint32_t board_adc_kernel_hz(void);   /* before the analog divider */
uint32_t board_adc_effective_hz(void);/* after the Rev V analog /2; 0 when unknown */
#endif