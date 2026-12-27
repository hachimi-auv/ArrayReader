#include "r16.h"
#include <math.h>

static const r16_segment_t k_segments[] = {
    {0u,     0.0,        0.125},
    {32000u, 4000.0,     1.0},
    {53000u, 25000.0,    25.0},
    {56000u, 100000.0,   250.0},
    {59600u, 1000000.0,  2500.0},
    {63200u, 10000000.0, 50000.0},
};

#define R16_SEG_COUNT (sizeof(k_segments) / sizeof(k_segments[0]))
#define R16_MAX_OHMS 100000000.0
#define R16_RAIL_LO 4u
#define R16_RAIL_HI 65531u

uint16_t r16_encode_ohms(double ohms)
{
    unsigned i;
    if (isnan(ohms) || isinf(ohms) || ohms < 0.0) return R16_CODE_INVALID;
    if (ohms > R16_MAX_OHMS) return R16_CODE_OVER_RANGE;
    for (i = (unsigned)R16_SEG_COUNT; i-- > 0u;) {
        if (ohms >= k_segments[i].start_ohms) {
            double n = floor((ohms - k_segments[i].start_ohms) / k_segments[i].step_ohms + 0.5);
            return (uint16_t)(k_segments[i].base + (unsigned)n);
        }
    }
    return R16_CODE_INVALID;
}

double r16_decode_ohms(uint16_t code)
{
    unsigned i;
    if (code > R16_CODE_MAX) return 0.0 / 0.0;
    for (i = (unsigned)R16_SEG_COUNT; i-- > 0u;) {
        if (code >= k_segments[i].base) {
            return k_segments[i].start_ohms +
                   (double)(code - k_segments[i].base) * k_segments[i].step_ohms;
        }
    }
    return 0.0 / 0.0;
}

void r16_analog_default(r16_analog_t *a, uint8_t mode)
{
    a->cf_f = 2.2e-9;
    a->vref_v = 3.3;
    a->vexc_v = 3.328 / 66.0;
    a->dt_s = (mode == 1u) ? 40e-6 : (mode == 3u ? 14e-6 : 51e-6);
}

uint16_t r16_code_from_point(const r16_point_samples_t *s, const r16_analog_t *a)
{
    int32_t plus_diff, minus_diff, delta;
    double dv, r;
    uint16_t raw[4];
    unsigned i;

    raw[0] = s->plus_early; raw[1] = s->plus_late;
    raw[2] = s->minus_early; raw[3] = s->minus_late;
    for (i = 0; i < 4u; ++i) {
        if (raw[i] <= R16_RAIL_LO || raw[i] >= R16_RAIL_HI) return R16_CODE_SATURATED;
    }
    plus_diff = (int32_t)s->plus_late - (int32_t)s->plus_early;
    minus_diff = (int32_t)s->minus_late - (int32_t)s->minus_early;
    delta = minus_diff - plus_diff;
    if (delta <= 0) return R16_CODE_INVALID;

    dv = (double)delta * a->vref_v / 65535.0;
    r = (2.0 * a->vexc_v * a->dt_s) / (a->cf_f * dv);
    if (!isfinite(r) || r < 0.0) return R16_CODE_INVALID;
    if (r > R16_MAX_OHMS) return R16_CODE_OVER_RANGE;
    if (r < 0.0) return R16_CODE_INVALID;
    return r16_encode_ohms(r);
}
