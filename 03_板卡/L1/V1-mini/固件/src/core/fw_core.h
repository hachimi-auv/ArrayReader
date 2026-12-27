/* L1 V1-mini 协议会话核心（与 MCU/定时器/ADC 分离，主机单测与目标固件共用）。
 *
 * 负责：INFO/STATUS/TEMP 组包、START/STOP/PING 权限、速率上限与离散化、
 * 心跳超时、重试去重、旧 START 退休、计数器、单次自动释放、故障停机通知。
 * 不直接碰硬件；通过 fw_core_hooks_t 通知发射队列和扫描器。
 */
#ifndef L1_FW_CORE_H
#define L1_FW_CORE_H

#include <stdint.h>
#include <stddef.h>
#include "proto.h"
#include "fw_version.h"

#ifdef __cplusplus
extern "C" {
#endif

#define FW_L1_ROWS            12u
#define FW_L1_COLS            12u
#define FW_L1_POINTS          (FW_L1_ROWS * FW_L1_COLS)
#define FW_L1_MODEL           1u
#define FW_L1_FMT             1u
#define FW_L1_MAP_ID          1u
#define FW_L1_PROTO_MINOR     1u
#define FW_L1_TICKS_PER_FRAME 24u
#define FW_L1_TICK_US_BP2     80u
#define FW_L1_TICK_US_F       41u

#define FW_CORE_ROLE_USB   1u
#define FW_CORE_ROLE_UART  2u

#define FW_CAP_SINGLE      1u
#define FW_CAP_CONTINUOUS  2u
#define FW_CAP_HIGH_SPEED  4u

#define FW_MAX_ACQ_MHZ     500000u
#define FW_USB_MAX_MHZ     500000u
#define FW_UART_MAX_MHZ    10000u

#define FW_HEARTBEAT_TIMEOUT_US 2000000u
#define FW_TEMP_STALE_US        3000000u
#define FW_DEDUPE_TTL_US        30000000u   /* >= 2 s, 30 s in candidate */
#define FW_DEDUPE_MAX           32u
#define FW_RETIRED_MAX          64u
#define FW_REPLY_MAX            256u
#define FW_OVERLOAD_STREAK      2u

enum fw_core_state {
    FW_ST_IDLE = 0,
    FW_ST_CONTINUOUS = 1,
    FW_ST_SINGLE = 2,
    FW_ST_FAULT = 3,
    FW_ST_STOPPING = 4
};

enum fw_core_fault {
    FW_FAULT_NONE = 0,
    FW_FAULT_ADC_DMA = 1,
    FW_FAULT_TIMEOUT = 2,
    FW_FAULT_LINK = 3,
    FW_FAULT_BACKLOG = 4,
    FW_FAULT_SELFTEST = 5
};

typedef struct fw_core_config {
    uint8_t  uid[12];
    uint32_t boot;
    uint16_t first_sid;           /* 生产=启动随机/代数；测试可为 9 */
    uint8_t  minor;
    char     app_version[65];     /* SemVer，1..64 字节，不带 v */
    char     hw_revision[65];     /* 硬件修订，首板 V1-mini */
    uint32_t max_acq_mhz;
    uint32_t max_port_usb_mhz;
    uint32_t max_port_uart_mhz;
    uint32_t caps_usb;
    uint32_t caps_uart;
    uint32_t usb_mode_mhz[4];     /* 下标 1..3；0=不公告该模式 */
    uint32_t uart_mode_mhz[4];
    uint16_t mode_tick_us[4];     /* B=80, P2=80, F=41 */
    uint16_t temp_period_ms;      /* 1000 */
    uint8_t  temp_source_id;      /* 1 */
    uint8_t  temp_kind;           /* 1 = MCU 结温 */
} fw_core_config_t;

typedef struct fw_core_hooks {
    void *ctx;
    /* Queue a complete frame. Returns 1 when accepted. 数据帧 is_data=1. */
    int  (*emit)(void *ctx, uint8_t role, const uint8_t *frame, uint16_t len, uint8_t is_data);
    /* F04: prepare hardware for START BEFORE the success ACK is queued.
     * Return 1 when the scan channels/timer/DMA were configured and armed
     * without enabling triggers. NULL means "no hardware to prepare" -> success. */
    int  (*scan_prepare)(void *ctx, uint8_t role, uint8_t mode, uint32_t frame_ticks,
                         uint32_t actual_mhz, uint8_t single, uint16_t sid);
    /* Called after the START ACK has been accepted by the TX queue. This commits
     * the prepared scan: preselected tick 0, 8 us establish, timer triggers on.
     * frame_ticks = N (>=24) is the number of 80/41 us ticks per frame slot. */
    void (*scan_start)(void *ctx, uint8_t role, uint8_t mode, uint32_t frame_ticks,
                       uint32_t actual_mhz, uint8_t single, uint16_t sid);
    /* Stop triggers/DMA and return pins to safe idle (idempotent, callable from main). */
    void (*scan_stop)(void *ctx, uint8_t reason);
    /* Drop queued (not in-flight) DATA frames for this role; return count discarded. */
    uint32_t (*discard_data)(void *ctx, uint8_t role);
} fw_core_hooks_t;

typedef struct fw_dedupe_entry {
    uint8_t  valid;
    uint8_t  role;
    uint8_t  req_type;
    uint16_t req_len;
    uint16_t req_sid;
    uint32_t seq;
    uint8_t  req_payload[12];
    uint32_t at_us;
    uint16_t reply_len;
    uint8_t  reply[FW_REPLY_MAX];
} fw_dedupe_entry_t;

typedef struct fw_retired_entry {
    uint8_t  valid;
    uint8_t  role;
    uint32_t seq;
    uint16_t req_len;
    uint8_t  req_payload[12];
    uint16_t reply_len;
    uint8_t  reply[FW_REPLY_MAX];
} fw_retired_entry_t;

typedef struct fw_core {
    fw_core_config_t cfg;
    fw_core_hooks_t  hooks;

    uint8_t  state;
    uint8_t  owner;         /* role or 0 */
    uint16_t sid;           /* current session, 0 = none */
    uint16_t next_sid;
    uint8_t  mode;
    uint32_t requested_mhz;
    uint32_t actual_mhz;
    uint32_t frame_ticks;
    uint8_t  fault;         /* last stop reason; cleared on next successful START */
    uint8_t  ready;         /* calibration/clock/supply initialised */
    uint32_t last_ping_us;
    uint32_t session_us;
    uint32_t data_seq;
    uint32_t consecutive_drops;

    uint32_t acquired;
    uint32_t sent;
    uint32_t drop_tx;
    uint32_t invalid_frame;
    uint32_t adc_overrun;
    uint32_t rx_crc_error;

    /* Temperature cache: status is PROTO_TEMP_*; value/sample valid only when status==0 */
    uint8_t  temp_status;
    int16_t  temp_centi;
    uint32_t temp_sample_us;

    fw_dedupe_entry_t  dedupe[FW_DEDUPE_MAX];
    fw_retired_entry_t retired[FW_RETIRED_MAX];
    uint16_t retired_next;

    uint32_t now_us;

    /* F05: extended monotonic microsecond clock for temperature-age latching.
     * It is advanced by every API call that carries now_us (handle/tick/link/
     * fault/slot); addition uses unsigned 32-bit differences, so the 71.6 min
     * TIM2 wrap extends the 64-bit clock instead of reviving old samples. */
    uint64_t clock_us64;
    uint32_t clock_last_us;
    uint8_t  clock_started;
    uint64_t temp_sample_us64;
} fw_core_t;

static inline int fw_core_owner_is_active(const fw_core_t *c)
{
    return c != 0 && (c->state == FW_ST_CONTINUOUS || c->state == FW_ST_SINGLE);
}

void fw_core_config_default(fw_core_config_t *cfg);
void fw_core_init(fw_core_t *c, const fw_core_config_t *cfg, const fw_core_hooks_t *hooks);

/* Feed one CRC-valid frame from the given physical interface (role 1=USB, 2=UART). */
void fw_core_handle_frame(fw_core_t *c, uint8_t role, const proto_frame_t *f, uint32_t now_us);
/* Call periodically from main loop: heartbeat timeout check. */
void fw_core_tick(fw_core_t *c, uint32_t now_us);
/* USB reset / unconfigured / suspend / disconnect => up=0. UART has no link event. */
void fw_core_link(fw_core_t *c, uint8_t role, int up, uint32_t now_us);
/* Force-stop active session with a FAULT code (ADC/DMA error, etc.). */
void fw_core_fault(fw_core_t *c, uint8_t fault, uint32_t now_us);

/* One complete acquired matrix slot. valid=0 -> whole frame discarded, invalid_frame++.
 * For a single START, this releases ownership after the frame is queued. */
void fw_core_slot(fw_core_t *c, const uint16_t *codes, uint32_t frame_us,
                  int valid, uint32_t now_us);

/* Update the temperature cache (target ADC3 service). status=0 needs valid centi/sample. */
void fw_core_temp_update(fw_core_t *c, uint8_t status, int16_t centi, uint32_t sample_us);

void fw_core_tx_done(fw_core_t *c, int is_data);
void fw_core_add_rx_crc_errors(fw_core_t *c, uint32_t n);
void fw_core_add_drop_tx(fw_core_t *c, uint32_t n);
void fw_core_set_ready(fw_core_t *c, int ready);

/* Compute discrete scheduler actual rate; returns 0 when impossible. */
uint32_t fw_core_compute_actual_mhz(uint8_t mode, uint32_t requested_mhz,
                                    const fw_core_config_t *cfg, uint32_t *out_ticks);

#ifdef __cplusplus
}
#endif
#endif