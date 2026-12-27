#ifndef L1_SCAN_H
#define L1_SCAN_H
#include <stdint.h>

int  scan_init(void);                    /* ZH: ADC1/TIM1/DMA 初始化+校准，1=成功。 EN: ADC1/TIM1/DMA init + calibration. 1=ok. */
/* ZH: F04：在成功 ACK 前做 prepare（检查/配置/武装，无触发），准备好返回1。
 *     ACK 入队后由 scan_commit() 开触发。
 * EN: F04: prepare (validate/configure/arm, no triggers) BEFORE the success ACK.
 *     Returns 1 when prepared. scan_commit() enables triggers after ACK is queued. */
int  scan_prepare(uint8_t mode, uint32_t frame_ticks, uint8_t single, uint16_t sid);
void scan_commit(void);
void scan_disarm(void);                  /* ZH: 幂等安全停止，主上下文。 EN: idempotent safe stop, main context. */
void scan_service(uint32_t now_us);      /* ZH: F03：快照+所有权块 -> R16 -> fw_core_slot。 EN: F03: snapshot+owned block -> R16 -> fw_core_slot. */
void scan_tim1_cc_isr(void);
void scan_dma_stream0_isr(void);
int  scan_is_armed(void);
int  scan_temp_window_available(uint32_t min_us); /* ZH: F05：安全的帧后空闲窗。 EN: F05: safe post-frame idle gap. */
int  scan_take_adc_errors(uint32_t *overrun_count, uint32_t *dma_err_count);
#endif
