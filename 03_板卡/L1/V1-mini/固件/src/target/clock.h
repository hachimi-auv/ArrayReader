#ifndef L1_CLOCK_H
#define L1_CLOCK_H
#include <stdint.h>
#include "adc_clock_plan.h"

#define BOARD_REV_ID_Y ADC_CLOCK_REV_Y
#define BOARD_REV_ID_V ADC_CLOCK_REV_V

int clock_init(void);           /* ZH: 0=成功。 EN: 0 = success. */
void board_read_uid(uint8_t uid[12]);
uint32_t board_rand32(void);    /* ZH: HWRNG；0=不可用。 EN: HWRNG; 0 means unavailable. */

/* ZH: F02：DBGMCU_IDCODE.REV_ID 及据此推导的 ADC 模拟时钟事实。
 *     Rev Y：PLL3_R=30 -> ADC 内核 16 MHz，无模拟 /2 -> 有效 16 MHz。
 *     Rev V：PLL3_R=15 -> ADC 内核 32 MHz，模拟 /2 -> 有效 16 MHz。
 *     其它修订未鉴定 -> board_rev_supported()==0，START 以 NOT_READY 拒绝（收回扫描能力）。
 * EN: F02: DBGMCU_IDCODE.REV_ID and the ADC analog clock facts derived from it.
 *     Rev Y: PLL3_R=30 -> ADC kernel 16 MHz, no analog /2 -> effective 16 MHz.
 *     Rev V: PLL3_R=15 -> ADC kernel 32 MHz, analog /2 -> effective 16 MHz.
 *     Any other revision is not qualified -> board_rev_supported()==0 and START is
 *     rejected as NOT_READY (the scanner capability is withheld). */
uint32_t board_rev_id(void);
int board_rev_supported(void);
uint32_t board_pll3r_div(void);       /* ZH: Y=30/V=15/未知回退30。 EN: 30 (Y) / 15 (V) / 30 (unknown fallback). */
uint32_t board_adc_kernel_hz(void);   /* ZH: 模拟分频前的内核频率。 EN: before the analog divider. */
uint32_t board_adc_effective_hz(void);/* ZH: 计 Rev V 模拟 /2 后；未知=0。 EN: after the Rev V analog /2; 0 when unknown. */
#endif