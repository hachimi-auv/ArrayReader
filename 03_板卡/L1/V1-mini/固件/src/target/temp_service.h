#ifndef L1_TEMP_SERVICE_H
#define L1_TEMP_SERVICE_H
#include <stdint.h>
int temp_service_init(void);
/* Call from main loop only when the scan is idle (allowed=1). 1 Hz attempts; returns
 * 1 if a new sample attempt happened. Never touches session state / heartbeat. */
int temp_service_poll(uint32_t now_us, int allowed);
#endif
