#ifndef L1_USB_APP_H
#define L1_USB_APP_H
#include <stdint.h>
#include "stm32h7xx_hal.h"
#include "usbd_core.h"
#include "usbd_cdc.h"

extern USBD_HandleTypeDef hUsbDeviceFS;
extern USBD_DescriptorsTypeDef USBD_Desc;
extern USBD_CDC_ItfTypeDef USBD_Interface_fops_FS;

int  usb_app_init(void);
int  usb_app_link_ready(void);       /* ZH: USBD dev_state==CONFIGURED（非挂起/复位）。 EN: USBD dev_state == CONFIGURED (not suspended/reset). */
int  usb_app_read_byte(uint8_t *b);
int  usb_app_rx_available(void);
int  usb_app_tx_start(const uint8_t *buf, uint16_t len); /* ZH: 1=接受。 EN: 1 if accepted. */
int  usb_app_tx_take_done(void);      /* ZH: 完成则消费1并返回1。 EN: consume 1 if completed. */
void usb_app_tx_clear_done(void);
void usb_app_rx_flush(void);
void usb_app_poll(void);

/* ZH: CDC 接口回调（实现在 usbd_cdc_if.c）。 EN: CDC interface callbacks (implemented in usbd_cdc_if.c). */
int8_t CDC_Init_FS(void);
int8_t CDC_DeInit_FS(void);
int8_t CDC_Control_FS(uint8_t cmd, uint8_t *pbuf, uint16_t length);
int8_t CDC_Receive_FS(uint8_t *Buf, uint32_t *Len);
int8_t CDC_TransmitCplt_FS(uint8_t *Buf, uint32_t *Len, uint8_t epnum);

#endif
