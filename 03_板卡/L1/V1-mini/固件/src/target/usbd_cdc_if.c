/* ZH: USB1（PA11/PA12 原生 FS）的 USB CDC ACM 类回调。
 * EN: USB CDC ACM class callbacks for USB1 (PA11/PA12 native FS). */
#include "usb_app.h"
#include <string.h>

static uint8_t s_cdc_rx_buf[64];
static uint8_t s_line_coding[7] = {0x00, 0xC2, 0x01, 0x00, 0x00, 0x00, 0x08}; /* ZH: 115200 8N1。 EN: 115200 8N1. */

USBD_CDC_ItfTypeDef USBD_Interface_fops_FS = {
    CDC_Init_FS,
    CDC_DeInit_FS,
    CDC_Control_FS,
    CDC_Receive_FS,
    CDC_TransmitCplt_FS
};

int8_t CDC_Init_FS(void)
{
    (void)USBD_CDC_SetRxBuffer(&hUsbDeviceFS, s_cdc_rx_buf);
    return USBD_OK;
}

int8_t CDC_DeInit_FS(void) { return USBD_OK; }

int8_t CDC_Control_FS(uint8_t cmd, uint8_t *pbuf, uint16_t length)
{
    (void)length;
    switch (cmd) {
    case CDC_SET_LINE_CODING:
        if (pbuf) memcpy(s_line_coding, pbuf, 7);
        break;
    case CDC_GET_LINE_CODING:
        if (pbuf) memcpy(pbuf, s_line_coding, 7);
        break;
    case CDC_SET_CONTROL_LINE_STATE:
    case CDC_SEND_BREAK:
        break;
    default:
        break;
    }
    return USBD_OK;
}

int8_t CDC_Receive_FS(uint8_t *Buf, uint32_t *Len)
{
    extern void usb_app_rx_push(const uint8_t *buf, uint32_t len);
    usb_app_rx_push(Buf, *Len);
    (void)USBD_CDC_SetRxBuffer(&hUsbDeviceFS, s_cdc_rx_buf);
    (void)USBD_CDC_ReceivePacket(&hUsbDeviceFS);
    return USBD_OK;
}

int8_t CDC_TransmitCplt_FS(uint8_t *Buf, uint32_t *Len, uint8_t epnum)
{
    extern void usb_app_tx_complete_from_isr(void);
    (void)Buf; (void)Len; (void)epnum;
    usb_app_tx_complete_from_isr();
    return USBD_OK;
}
