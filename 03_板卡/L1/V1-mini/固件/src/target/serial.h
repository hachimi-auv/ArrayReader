#ifndef L1_SERIAL_H
#define L1_SERIAL_H
#include <stdint.h>
int uart1_init(void);
int uart1_read_byte(uint8_t *b);
int uart1_tx_start(const uint8_t *buf, uint16_t len); /* ZH: 1=已启动，0=忙/错误。 EN: 1 started, 0 busy/error. */
int uart1_tx_busy(void);
void uart1_tx_abort(void);
int uart1_tx_take_done(void);
#endif