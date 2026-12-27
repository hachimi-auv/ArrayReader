#ifndef L1_TEMP_SERVICE_H
#define L1_TEMP_SERVICE_H
#include <stdint.h>
int temp_service_init(void);
/* ZH: 仅当扫描允许时由主循环调用（allowed=1；空闲或安全 idle 窗）。1 Hz 尝试；若发生一次
 *     新采样尝试则返回1。绝不改变会话状态/心跳。
 * EN: Call from the main loop only when the scan allows it (allowed=1; idle or a safe idle
 *     window). 1 Hz attempts; returns 1 if a new sample attempt happened. Never touches
 *     session state / heartbeat. */
int temp_service_poll(uint32_t now_us, int allowed);
#endif
