#ifndef L1_USBD_CONF_H
#define L1_USBD_CONF_H
#include "stm32h7xx_hal.h"
#include <string.h>

#define DEVICE_FS                   0U
#define USBD_MAX_NUM_INTERFACES     1U
#define USBD_MAX_NUM_CONFIGURATION  1U
#define USBD_MAX_STR_DESC_SIZ       512U
#define USBD_DEBUG_LEVEL            0U
#define USBD_LPM_ENABLED            0U
#define USBD_SELF_POWERED           1U
#define USBD_MAX_POWER              100U
#define USBD_SUPPORT_USER_STRING_DESC 0U
#define USBD_CLASS_USER_STRING_DESC 0U
#define USBD_CLASS_BOS_ENABLED      0U

void *USBD_static_malloc(uint32_t size);
void USBD_static_free(void *ptr);
#define USBD_malloc   (void *)USBD_static_malloc
#define USBD_free     USBD_static_free
#define USBD_memset   memset
#define USBD_memcpy   memcpy

#endif
