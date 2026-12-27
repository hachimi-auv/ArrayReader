/* ZH: R16 分段电阻码 + 理想 CTIA 表观电阻换算（未做逐列校准）。
 * EN: R16 piecewise resistance code + ideal CTIA apparent-resistance conversion (no per-column calibration). */
#ifndef L1_R16_H
#define L1_R16_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define R16_CODE_MAX        65000u
#define R16_CODE_SATURATED  0xFFFDu
#define R16_CODE_OVER_RANGE 0xFFFEu
#define R16_CODE_INVALID    0xFFFFu

/* ZH: 与 02_通信与协议/examples/resistance16.py 相同的分段。
 * EN: Same piecewise segments as 02_通信与协议/examples/resistance16.py. */
typedef struct r16_segment {
    uint16_t base;
    double   start_ohms;
    double   step_ohms;
} r16_segment_t;

/* ZH: 把电阻（Ω）量化为 R16。负值/NaN/Inf -> INVALID；>100 MΩ -> OVER_RANGE。
 * EN: Quantize resistance (ohm) to R16. Negative/NaN/Inf -> INVALID; >100 MOhm -> OVER_RANGE. */
uint16_t r16_encode_ohms(double ohms);
/* ZH: 供主机单测和文档用，固件不依赖。状态码/保留码返回 NaN (0/0)。
 * EN: For host unit tests and documentation only; firmware does not depend on it. Status/reserved codes return NaN (0/0). */
double r16_decode_ohms(uint16_t code);

/* ZH: 模拟前端标称参数（未校准，不能当精度声明）。
 *     cf_f=积分电容（F）；vref_v=ADC 满量程（V）；vexc_v=激励幅值（V）=A3V3/66；
 *     dt_s=早/晚采样间隔（s）(B=40e-6, P2=51e-6, F=14e-6)。
 * EN: Nominal analog-front-end parameters (uncalibrated; not an accuracy claim).
 *     cf_f=integration capacitor (F); vref_v=ADC full scale (V); vexc_v=excitation amplitude (V)=A3V3/66;
 *     dt_s=early/late sample interval (s) (B=40e-6, P2=51e-6, F=14e-6).
 */
typedef struct r16_analog {
    double cf_f;
    double vref_v;
    double vexc_v;
    double dt_s;
} r16_analog_t;

/* ZH: 单个点一组早/晚差分采样。plus_* 是正激励（PD8 高），minus_* 是负激励（PD8 低）。
 *     正/负激励仍是固定行发列收，不是反扫或双向读出。
 * EN: One early/late differential sample set for a point. plus_* is positive excitation (PD8 high),
 *     minus_* is negative excitation (PD8 low). Positive/negative excitation is still a fixed
 *     row-drive/column-receive scan, not reverse or bidirectional readout. */
typedef struct r16_point_samples {
    uint16_t plus_early;
    uint16_t plus_late;
    uint16_t minus_early;
    uint16_t minus_late;
} r16_point_samples_t;

/* ZH: mode：1=B（dt 40us）、2=P2（dt 51us）、3=F（dt 14us）。
 * EN: mode: 1=B (dt 40us), 2=P2 (dt 51us), 3=F (dt 14us). */
void r16_analog_default(r16_analog_t *a, uint8_t mode);

/* ZH: 每点按下列次序判定：
 *     1) 任一原始值为截幅（<=4 或 >=65531） -> SATURATED 0xFFFD；
 *     2) delta=(minus_late-minus_early)-(plus_late-plus_early) <=0 -> INVALID；
 *     3) 理想表观电阻 R=2*Vexc*dt/(Cf*ΔV) 后一次量化成 R16；R>100MΩ -> OVER_RANGE。
 *     未做零点/增益/线阻逐列补偿：这是“表观电阻，未补偿”，不是精度声明。
 * EN: Per point, in this order:
 *     1) any raw value at a rail (<=4 or >=65531) -> SATURATED 0xFFFD;
 *     2) delta=(minus_late-minus_early)-(plus_late-plus_early) <=0 -> INVALID;
 *     3) quantize the ideal apparent resistance R=2*Vexc*dt/(Cf*dV) once into R16; R>100 MOhm -> OVER_RANGE.
 *     No per-column zero/gain/lead-resistance compensation: this is an "apparent resistance, uncompensated",
 *     not an accuracy claim.
 */
uint16_t r16_code_from_point(const r16_point_samples_t *s, const r16_analog_t *a);

#ifdef __cplusplus
}
#endif
#endif
