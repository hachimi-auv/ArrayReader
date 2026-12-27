/* STM32H743 内部温度传感器 + VREFINT 的整数校正计算（与 ADC 驱动分离，可主机单测）。 */
#ifndef L1_TEMP_CAL_H
#define L1_TEMP_CAL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* STM32H743 Rev Y -> TS_CAL2 在 110°C；Rev V -> 130°C。
 * 数值来自 ST 官方 LL 头 (STM32H7xx HAL driver, stm32h7xx_ll_adc.h) 的
 * TEMPSENSOR_CAL2_TEMP 宏及 DBGMCU_IDCODE.REV_ID。 */
#define TEMP_REV_ID_Y 0x1003u
#define TEMP_REV_ID_V 0x2003u
#define TEMP_CAL1_CENTI 3000
#define TEMP_VALID_MIN_CENTI (-4000)   /* -40.00 °C, 板级允许的编码范围（非精度声明） */
#define TEMP_VALID_MAX_CENTI (15000)   /* 150.00 °C */

typedef struct temp_cal {
    uint16_t vrefint_cal;
    uint16_t ts_cal1;
    uint16_t ts_cal2;
    int16_t  t1_centi;   /* 固定 3000 */
    int16_t  t2_centi;   /* Rev Y 11000 / Rev V 13000 */
    uint8_t  revision;   /* 1 = Rev Y, 2 = Rev V, 0 = unknown */
} temp_cal_t;

/* Returns 1 when rev_id is a supported H743 revision, fills *out. Else 0. */
int temp_cal_for_revision(uint32_t rev_id, temp_cal_t *out);

/* TSn = TSraw * VREFINT_CAL / VREFINTraw
 * T = T1 + (TSn - TS_CAL1) * (T2 - T1) / (TS_CAL2 - TS_CAL1)
 * 用 64 位中间值，只在最后舍入到 0.01 °C（半格远离零）。
 * 返回 PROTO_TEMP_VALID(0) 或 PROTO_TEMP_FAULT(3)/CAL_ERROR(4)/RANGE_ERROR(5)。
 * 本函数不读硬件；出厂校准字合法性需要调用方一并检查。 */
uint8_t temp_cal_solve(uint16_t ts_raw, uint16_t vref_raw,
                       const temp_cal_t *cal, int16_t *out_centi);

/* 校准字/分母合法性（不依赖具体芯片）。 */
int temp_cal_words_valid(const temp_cal_t *cal);

#ifdef __cplusplus
}
#endif
#endif
