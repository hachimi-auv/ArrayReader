#ifndef L1_SCAN_H
#define L1_SCAN_H
#include <stdint.h>

int  scan_init(void);                    /* ADC1/TIM1/DMA init + calibration. 1=ok */
/* F04: prepare (validate/configure/arm, no triggers) BEFORE the success ACK.
 * Returns 1 when prepared. scan_commit() enables triggers after ACK is queued. */
int  scan_prepare(uint8_t mode, uint32_t frame_ticks, uint8_t single, uint16_t sid);
void scan_commit(void);
void scan_disarm(void);                  /* idempotent safe stop, main context */
void scan_service(uint32_t now_us);      /* F03: snapshot+owned block -> R16 -> fw_core_slot */
void scan_tim1_cc_isr(void);
void scan_dma_stream0_isr(void);
int  scan_is_armed(void);
int  scan_temp_window_available(uint32_t min_us); /* F05: safe post-frame idle gap */
int  scan_take_adc_errors(uint32_t *overrun_count, uint32_t *dma_err_count);
#endif
