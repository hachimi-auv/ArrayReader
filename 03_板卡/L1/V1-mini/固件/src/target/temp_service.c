/* ZH: ADC3 内部 MCU 结温 + VREFINT，1 Hz、低优先级。ADC3_IN18(TEMPSENSOR) 用 387.5 周期
 *     采样窗（16 MHz 时约 24.22 µs）；先读 VREFINT 再读温度传感器。数值计算在 temp_cal.c。
 *     温度缓存更新绝不启动或改变扫描状态机。1.0.1 起亦可在低速连续会话的 post-frame
 *     空闲窗（scan_temp_window_available，>=20 ms）内采样。
 * EN: ADC3 internal MCU junction temperature + VREFINT, 1 Hz, low priority. ADC3_IN18
 *     (TEMPSENSOR) uses a 387.5-cycle sampling window (~24.22 us at 16 MHz); VREFINT is read
 *     before the temperature sensor. Arithmetic is in temp_cal.c. Temperature cache updates
 *     never start or alter the scan state machine. From 1.0.1 they may also run in a low-rate
 *     post-frame idle window (scan_temp_window_available, >=20 ms).
 */
#include "temp_service.h"
#include "timebase.h"
#include "clock.h"
#include "temp_cal.h"
#include "fw_core.h"
#include "stm32h7xx_hal.h"
#include "stm32h7xx_ll_adc.h"
#include <string.h>

extern fw_core_t g_core;

static ADC_HandleTypeDef hadc3;
static uint8_t s_ready;
static uint8_t s_cal_ok;
static temp_cal_t s_cal;
static uint32_t s_last_attempt;
static int s_attempted_once;

static int temp_adc3_init(void)
{
    ADC_ChannelConfTypeDef c;
    __HAL_RCC_ADC3_CLK_ENABLE();

    memset(&hadc3, 0, sizeof(hadc3));
    hadc3.Instance = ADC3;
    hadc3.Init.ClockPrescaler = ADC_CLOCK_ASYNC_DIV1;
    hadc3.Init.Resolution = ADC_RESOLUTION_16B;
    hadc3.Init.ScanConvMode = ADC_SCAN_ENABLE;
    hadc3.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
    hadc3.Init.LowPowerAutoWait = DISABLE;
    hadc3.Init.ContinuousConvMode = DISABLE;
    hadc3.Init.NbrOfConversion = 2;
    hadc3.Init.DiscontinuousConvMode = DISABLE;
    hadc3.Init.NbrOfDiscConversion = 1;
    hadc3.Init.ExternalTrigConv = ADC_SOFTWARE_START;
    hadc3.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_NONE;
    hadc3.Init.ConversionDataManagement = ADC_CONVERSIONDATA_DR;
    hadc3.Init.Overrun = ADC_OVR_DATA_OVERWRITTEN;
    hadc3.Init.LeftBitShift = ADC_LEFTBITSHIFT_NONE;
    hadc3.Init.OversamplingMode = DISABLE;
    if (HAL_ADC_Init(&hadc3) != HAL_OK) return 0;

    memset(&c, 0, sizeof(c));
    c.Channel = ADC_CHANNEL_VREFINT;
    c.Rank = ADC_REGULAR_RANK_1;
    c.SamplingTime = ADC_SAMPLETIME_387CYCLES_5;
    c.SingleDiff = ADC_SINGLE_ENDED;
    c.OffsetNumber = ADC_OFFSET_NONE;
    if (HAL_ADC_ConfigChannel(&hadc3, &c) != HAL_OK) return 0;

    memset(&c, 0, sizeof(c));
    c.Channel = ADC_CHANNEL_TEMPSENSOR;
    c.Rank = ADC_REGULAR_RANK_2;
    c.SamplingTime = ADC_SAMPLETIME_387CYCLES_5;
    c.SingleDiff = ADC_SINGLE_ENDED;
    c.OffsetNumber = ADC_OFFSET_NONE;
    if (HAL_ADC_ConfigChannel(&hadc3, &c) != HAL_OK) return 0;

    if (HAL_ADCEx_Calibration_Start(&hadc3, ADC_CALIB_OFFSET, ADC_SINGLE_ENDED) != HAL_OK) return 0;
    return 1;
}

int temp_service_init(void)
{
    uint32_t rev;

    s_cal_ok = 0u;
    s_ready = 0u;
    s_last_attempt = 0u;
    s_attempted_once = 0;

    memset(&s_cal, 0, sizeof(s_cal));
    rev = board_rev_id();
    if (!temp_cal_for_revision(rev, &s_cal)) {
        s_cal_ok = 0u;      /* ZH: 未知硅版本 -> 校准错误状态。 EN: unknown silicon revision -> calibration error status. */
    } else {
        s_cal.vrefint_cal = *VREFINT_CAL_ADDR;
        s_cal.ts_cal1 = *TEMPSENSOR_CAL1_ADDR;
        s_cal.ts_cal2 = *TEMPSENSOR_CAL2_ADDR;
        s_cal_ok = (uint8_t)temp_cal_words_valid(&s_cal);
    }
    s_ready = (uint8_t)temp_adc3_init();
    return s_ready;
}

static int temp_take_sample(int16_t *centi, uint8_t *status, uint32_t *sample_us)
{
    uint32_t vref_raw, ts_raw;
    uint8_t st;

    if (HAL_ADC_Start(&hadc3) != HAL_OK) { *status = PROTO_TEMP_FAULT; return 0; }
    if (HAL_ADC_PollForConversion(&hadc3, 10u) != HAL_OK) {
        (void)HAL_ADC_Stop(&hadc3); *status = PROTO_TEMP_FAULT; return 0;
    }
    vref_raw = HAL_ADC_GetValue(&hadc3);
    if (HAL_ADC_PollForConversion(&hadc3, 10u) != HAL_OK) {
        (void)HAL_ADC_Stop(&hadc3); *status = PROTO_TEMP_FAULT; return 0;
    }
    ts_raw = HAL_ADC_GetValue(&hadc3);
    (void)HAL_ADC_Stop(&hadc3);
    *sample_us = board_now_us();

    st = temp_cal_solve((uint16_t)ts_raw, (uint16_t)vref_raw, &s_cal, centi);
    *status = st;
    return st == PROTO_TEMP_VALID;
}

int temp_service_poll(uint32_t now_us, int allowed)
{
    int16_t centi = 0;
    uint8_t st = PROTO_TEMP_FAULT;
    uint32_t sample_us = 0u;

    if (!s_attempted_once) {
        s_attempted_once = 1;
        s_last_attempt = now_us;
        if (!s_ready) {
            fw_core_temp_update(&g_core, PROTO_TEMP_FAULT, 0, 0u);
            return 1;
        }
        if (!s_cal_ok) {
            fw_core_temp_update(&g_core, PROTO_TEMP_CAL_ERROR, 0, 0u);
            return 1;
        }
        if (!allowed) return 1;
        if (temp_take_sample(&centi, &st, &sample_us)) fw_core_temp_update(&g_core, PROTO_TEMP_VALID, centi, sample_us);
        else fw_core_temp_update(&g_core, st, 0, 0u);
        return 1;
    }

    if (!allowed) return 0;
    if ((uint32_t)(now_us - s_last_attempt) < 1000000u) return 0;
    s_last_attempt = now_us;

    if (!s_ready) { fw_core_temp_update(&g_core, PROTO_TEMP_FAULT, 0, 0u); return 1; }
    if (!s_cal_ok) { fw_core_temp_update(&g_core, PROTO_TEMP_CAL_ERROR, 0, 0u); return 1; }

    if (temp_take_sample(&centi, &st, &sample_us)) fw_core_temp_update(&g_core, PROTO_TEMP_VALID, centi, sample_us);
    else fw_core_temp_update(&g_core, st, 0, 0u);
    return 1;
}