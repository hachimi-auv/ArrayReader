/* ZH: USB1 全速 CDC 描述符。iSerial 由 H743 的 96 位 UID 派生。
 * EN: USB1 full-speed CDC descriptors. iSerial is derived from the H743 96-bit UID. */
#include "usb_app.h"
#include "usbd_def.h"
#include "clock.h"
#include <string.h>

#define USBD_VID              0x0483
#define USBD_PID              0x5740
#define USBD_LANGID_STRING    0x0409

static uint8_t s_str_desc[USBD_MAX_STR_DESC_SIZ];
static uint8_t s_serial_desc[2 + 24 * 2];

static uint8_t *get_device_desc(USBD_SpeedTypeDef speed, uint16_t *length);
static uint8_t *get_langid_desc(USBD_SpeedTypeDef speed, uint16_t *length);
static uint8_t *get_mfc_desc(USBD_SpeedTypeDef speed, uint16_t *length);
static uint8_t *get_product_desc(USBD_SpeedTypeDef speed, uint16_t *length);
static uint8_t *get_serial_desc(USBD_SpeedTypeDef speed, uint16_t *length);
static uint8_t *get_config_desc(USBD_SpeedTypeDef speed, uint16_t *length);
static uint8_t *get_interface_desc(USBD_SpeedTypeDef speed, uint16_t *length);

USBD_DescriptorsTypeDef USBD_Desc = {
    get_device_desc,
    get_langid_desc,
    get_mfc_desc,
    get_product_desc,
    get_serial_desc,
    get_config_desc,
    get_interface_desc
};

static const uint8_t device_desc[USB_LEN_DEV_DESC] = {
    0x12, USB_DESC_TYPE_DEVICE, 0x00, 0x02,
    0x02, 0x02, 0x00, USB_MAX_EP0_SIZE,
    (uint8_t)(USBD_VID & 0xFF), (uint8_t)(USBD_VID >> 8),
    (uint8_t)(USBD_PID & 0xFF), (uint8_t)(USBD_PID >> 8),
    0x00, 0x01,
    USBD_IDX_MFC_STR, USBD_IDX_PRODUCT_STR, USBD_IDX_SERIAL_STR, USBD_MAX_NUM_CONFIGURATION
};
static const uint8_t langid_desc[USB_LEN_LANGID_STR_DESC] = {
    USB_LEN_LANGID_STR_DESC, USB_DESC_TYPE_STRING,
    (uint8_t)(USBD_LANGID_STRING & 0xFF), (uint8_t)(USBD_LANGID_STRING >> 8)
};

static uint8_t *get_device_desc(USBD_SpeedTypeDef speed, uint16_t *length)
{
    (void)speed; *length = (uint16_t)sizeof(device_desc); return (uint8_t *)device_desc;
}
static uint8_t *get_langid_desc(USBD_SpeedTypeDef speed, uint16_t *length)
{
    (void)speed; *length = (uint16_t)sizeof(langid_desc); return (uint8_t *)langid_desc;
}
static uint8_t *get_mfc_desc(USBD_SpeedTypeDef speed, uint16_t *length)
{
    (void)speed; USBD_GetString((uint8_t *)"ArrayReader", s_str_desc, length); return s_str_desc;
}
static uint8_t *get_product_desc(USBD_SpeedTypeDef speed, uint16_t *length)
{
    (void)speed; USBD_GetString((uint8_t *)"L1 V1-mini 12x12 Array Reader", s_str_desc, length); return s_str_desc;
}
static uint8_t *get_config_desc(USBD_SpeedTypeDef speed, uint16_t *length)
{
    (void)speed; USBD_GetString((uint8_t *)"CDC Config", s_str_desc, length); return s_str_desc;
}
static uint8_t *get_interface_desc(USBD_SpeedTypeDef speed, uint16_t *length)
{
    (void)speed; USBD_GetString((uint8_t *)"CDC Interface", s_str_desc, length); return s_str_desc;
}
static uint8_t *get_serial_desc(USBD_SpeedTypeDef speed, uint16_t *length)
{
    static const char hx[] = "0123456789ABCDEF";
    uint8_t uid[12];
    unsigned i;
    (void)speed;
    board_read_uid(uid);
    s_serial_desc[0] = (uint8_t)sizeof(s_serial_desc);
    s_serial_desc[1] = USB_DESC_TYPE_STRING;
    for (i = 0; i < 12u; ++i) {
        s_serial_desc[2u + 4u * i + 0u] = (uint8_t)hx[(uid[i] >> 4) & 0xFu];
        s_serial_desc[2u + 4u * i + 1u] = 0u;
        s_serial_desc[2u + 4u * i + 2u] = (uint8_t)hx[uid[i] & 0xFu];
        s_serial_desc[2u + 4u * i + 3u] = 0u;
    }
    *length = (uint16_t)sizeof(s_serial_desc);
    return s_serial_desc;
}
