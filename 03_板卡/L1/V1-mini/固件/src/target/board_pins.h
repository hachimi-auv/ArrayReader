#ifndef L1_BOARD_PINS_H
#define L1_BOARD_PINS_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ZH: L1 V1-mini 逻辑行列 -> MCU 引脚/ADC 通道（03_板卡/L1/V1-mini/02_固件编写指南.md 表）。
 *     行序号 0..11 = 指南的序号 1..12。
 * EN: L1 V1-mini logical rows/columns -> MCU pins/ADC channels (guide table).
 *     Row index 0..11 = guide index 1..12. */
extern const uint8_t l1_row_pe_pin[12];       /* ZH: PE4..PE15，非顺序。 EN: PE4..PE15, scrambled order. */
extern const uint8_t l1_col_adc_channel[12];  /* ZH: ADC1 输入通道号。 EN: ADC1 input channel numbers. */

#define L1_ROWS 12u
#define L1_COLS 12u
#define L1_ROW_PORT_MASK 0x0000FFF0u
#define L1_POL_PIN 8u                 /* ZH: PD8 高=VREF+，低=VREF-。 EN: PD8: high=VREF+, low=VREF-. */
#define L1_PB15_PIN 15u

/* ZH: 最早安全状态：PB15 锁存先置高后再输出，PE4..15 全低，PD8 低。需在时钟配置前调用。
 * EN: Earliest safe state: latch PB15 high before enabling output, PE4..15 low, PD8 low. Call before clock config. */
void board_early_safe_state(void);
/* ZH: 完整外设初始化（ADC 模拟脚、行脚、POL、PB15 空闲高）。
 * EN: Full peripheral init (ADC analog pins, row pins, POL, PB15 idle high). */
void board_gpio_init(void);
int  board_pin_map_selfcheck(void);

/* ZH: tick=row*2+polarity（0=正/VREF+，1=负/VREF-）。顺序：清旧行 -> 设 POL -> 置目标行。
 * EN: tick = row*2 + polarity (0=positive/VREF+, 1=negative/VREF-). Order: clear old row -> set POL -> assert row. */
void board_set_tick(uint8_t tick);
void board_set_polarity(int positive);
void board_rows_clear(void);

/* ZH: PB15 交还 GPIO 高预置，或切回 TIM1_CH3N 的 AF1。
 * EN: Return PB15 to GPIO high-preset, or switch it back to TIM1_CH3N AF1. */
void board_pb15_gpio_high(void);
void board_pb15_to_tim1_ch3n(void);

#ifdef __cplusplus
}
#endif
#endif
