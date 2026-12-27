#include "temp_cal.h"
#include "proto.h"
#include <stddef.h>

int temp_cal_for_revision(uint32_t rev_id, temp_cal_t *out)
{
    if (out == NULL) return 0;
    out->t1_centi = TEMP_CAL1_CENTI;
    if (rev_id == TEMP_REV_ID_Y) {
        out->t2_centi = 11000;
        out->revision = 1u;
        return 1;
    }
    if (rev_id == TEMP_REV_ID_V) {
        out->t2_centi = 13000;
        out->revision = 2u;
        return 1;
    }
    out->t2_centi = 0;
    out->revision = 0u;
    return 0;
}

int temp_cal_words_valid(const temp_cal_t *cal)
{
    if (cal == NULL) return 0;
    if (cal->vrefint_cal == 0u || cal->vrefint_cal == 0xFFFFu) return 0;
    if (cal->ts_cal1 == 0u || cal->ts_cal1 == 0xFFFFu) return 0;
    if (cal->ts_cal2 == 0u || cal->ts_cal2 == 0xFFFFu) return 0;
    if (cal->ts_cal2 <= cal->ts_cal1) return 0;
    if (cal->t2_centi <= cal->t1_centi) return 0;
    if (cal->revision == 0u) return 0;
    return 1;
}

static int64_t temp_round_div(int64_t num, int64_t den)
{
    if (den == 0) return 0;
    if (num >= 0) return (num + den / 2) / den;
    return -(((-num) + den / 2) / den);
}

uint8_t temp_cal_solve(uint16_t ts_raw, uint16_t vref_raw,
                       const temp_cal_t *cal, int16_t *out_centi)
{
    int64_t num, den, t;
    if (!temp_cal_words_valid(cal)) return PROTO_TEMP_CAL_ERROR;
    if (ts_raw == 0u || vref_raw == 0u || ts_raw == 0xFFFFu || vref_raw == 0xFFFFu) {
        return PROTO_TEMP_FAULT;
    }
    /* ZH: 先不除的精确式：T = T1 + (TSraw*VCAL - C1*Vraw) * (T2-T1) / ((C2-C1)*Vraw)
     * EN: Exact integer expression, divided only at the end: T = T1 + (TSraw*VCAL - C1*Vraw) * (T2-T1) / ((C2-C1)*Vraw) */
    num = ((int64_t)ts_raw * (int64_t)cal->vrefint_cal -
           (int64_t)cal->ts_cal1 * (int64_t)vref_raw) *
          (int64_t)(cal->t2_centi - cal->t1_centi);
    den = (int64_t)(cal->ts_cal2 - cal->ts_cal1) * (int64_t)vref_raw;
    t = (int64_t)cal->t1_centi + temp_round_div(num, den);
    if (t < TEMP_VALID_MIN_CENTI || t > TEMP_VALID_MAX_CENTI) return PROTO_TEMP_RANGE_ERROR;
    if (out_centi != NULL) *out_centi = (int16_t)t;
    return PROTO_TEMP_VALID;
}
