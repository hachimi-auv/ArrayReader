/* ZH: USB1 CDC 应用胶水：中断填 RX 环、TX 完成标志、链路状态。
 * EN: USB1 CDC app glue: RX ring from interrupt, TX completion flag, link state. */
#include "usb_app.h"
#include "usbd_def.h"
#include <string.h>

USBD_HandleTypeDef hUsbDeviceFS;

#define USB_RX_RING 1024u
static volatile uint8_t s_usb_rx[USB_RX_RING];
static volatile uint16_t s_usb_head, s_usb_tail;
static volatile uint8_t s_usb_tx_done;

void usb_app_rx_push(const uint8_t *buf, uint32_t len)
{
    uint32_t i;
    for (i = 0; i < len; ++i) {
        uint16_t next = (uint16_t)((s_usb_head + 1u) % USB_RX_RING);
        if (next == s_usb_tail) break;   /* ZH: 环满：丢弃尾部字节。 EN: ring full: drop tail byte. */
        s_usb_rx[s_usb_head] = buf[i];
        s_usb_head = next;
    }
}

void usb_app_tx_complete_from_isr(void) { s_usb_tx_done = 1u; }

int usb_app_init(void)
{
    s_usb_head = s_usb_tail = 0u;
    s_usb_tx_done = 0u;
    if (USBD_Init(&hUsbDeviceFS, &USBD_Desc, DEVICE_FS) != USBD_OK) return 0;
    if (USBD_RegisterClass(&hUsbDeviceFS, USBD_CDC_CLASS) != USBD_OK) return 0;
    if (USBD_CDC_RegisterInterface(&hUsbDeviceFS, &USBD_Interface_fops_FS) != USBD_OK) return 0;
    if (USBD_Start(&hUsbDeviceFS) != USBD_OK) return 0;
    return 1;
}

int usb_app_link_ready(void)
{
    return (hUsbDeviceFS.dev_state == USBD_STATE_CONFIGURED) ? 1 : 0;
}

int usb_app_read_byte(uint8_t *b)
{
    if (s_usb_head == s_usb_tail) return 0;
    *b = s_usb_rx[s_usb_tail];
    s_usb_tail = (uint16_t)((s_usb_tail + 1u) % USB_RX_RING);
    return 1;
}
int usb_app_rx_available(void) { return s_usb_head != s_usb_tail; }
void usb_app_rx_flush(void) { s_usb_tail = s_usb_head; }

int usb_app_tx_start(const uint8_t *buf, uint16_t len)
{
    if (!usb_app_link_ready()) return 0;
    s_usb_tx_done = 0u;
    if (USBD_CDC_SetTxBuffer(&hUsbDeviceFS, (uint8_t *)buf, len) != USBD_OK) return 0;
    if (USBD_CDC_TransmitPacket(&hUsbDeviceFS) != USBD_OK) return 0;
    return 1;
}
int usb_app_tx_take_done(void)
{
    if (s_usb_tx_done) { s_usb_tx_done = 0u; return 1; }
    return 0;
}
void usb_app_tx_clear_done(void) { s_usb_tx_done = 0u; }
void usb_app_poll(void) { /* ZH: 状态经 usb_app_link_ready() 读取；保留接口供将来。 EN: state is polled through usb_app_link_ready(); kept for future. */ }
