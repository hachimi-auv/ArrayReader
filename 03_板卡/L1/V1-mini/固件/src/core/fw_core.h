/* ZH: L1 V1-mini 协议会话核心（与 MCU/定时器/ADC 分离，主机单测与目标固件共用）。
 *     负责：INFO/STATUS/TEMP 组包、START/STOP/PING 权限、速率上限与离散化、心跳超时、
 *     重试去重、旧 START 退休、计数器、单次自动释放、故障停机通知。不直接碰硬件；
 *     通过 fw_core_hooks_t 通知发射队列和扫描器。
 * EN: L1 V1-mini protocol session core (separate from MCU/timers/ADC; shared by host tests and target).
 *     Owns INFO/STATUS/TEMP composition, START/STOP/PING permissions, rate limits and
 *     discretisation, heartbeat timeout, dedupe, retired START, counters, single auto-release and
 *     fault-stop notices. It does not touch hardware; fw_core_hooks_t notifies the TX queue and scanner.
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
#define FW_DEDUPE_TTL_US        30000000u   /* ZH: >=2 s；候选为30 s。 EN: >= 2 s, 30 s in candidate. */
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
    uint16_t first_sid;           /* ZH: 生产=启动随机/代数；测试可为9。 EN: production=random/generation at boot; tests may use 9. */
    uint8_t  minor;
    char     app_version[65];     /* ZH: SemVer，1..64 字节，不带 v。 EN: SemVer, 1..64 bytes, without "v". */
    char     hw_revision[65];     /* ZH: 硬件修订，首板 V1-mini。 EN: hardware revision, first board V1-mini. */
    uint32_t max_acq_mhz;
    uint32_t max_port_usb_mhz;
    uint32_t max_port_uart_mhz;
    uint32_t caps_usb;
    uint32_t caps_uart;
    uint32_t usb_mode_mhz[4];     /* ZH: 下标1..3；0=不公告该模式。 EN: index 1..3; 0 = do not announce that mode. */
    uint32_t uart_mode_mhz[4];
    uint16_t mode_tick_us[4];     /* ZH: B=80、P2=80、F=41 µs。 EN: B=80, P2=80, F=41 us. */
    uint16_t temp_period_ms;      /* ZH: 1000 ms。 EN: 1000 ms. */
    uint8_t  temp_source_id;      /* ZH: 1。 EN: 1. */
    uint8_t  temp_kind;           /* ZH: 1=MCU 结温。 EN: 1 = MCU die temperature. */
} fw_core_config_t;

typedef struct fw_core_hooks {
    void *ctx;
    /* ZH: 将完整帧送入发送队列；接受返回1；is_data=1 表示 DATA 帧。
     * EN: Queue a complete frame; returns 1 when accepted; is_data=1 for DATA frames. */
    int  (*emit)(void *ctx, uint8_t role, const uint8_t *frame, uint16_t len, uint8_t is_data);
    /* ZH: F04：在成功 ACK 入队之前准备 START 硬件。配置/武装扫描通道、定时器、DMA 而未开触发
     *     时返回1。NULL 表示“无需准备硬件” -> 成功。
     * EN: F04: prepare hardware for START BEFORE the success ACK is queued. Return 1 when the
     *     scan channels/timer/DMA were configured and armed without enabling triggers.
     *     NULL means "no hardware to prepare" -> success. */
    int  (*scan_prepare)(void *ctx, uint8_t role, uint8_t mode, uint32_t frame_ticks,
                         uint32_t actual_mhz, uint8_t single, uint16_t sid);
    /* ZH: 在 START ACK 被 TX 队列接受后调用；提交已准备的扫描：预选 tick0、8 µs 建立、
     *     打开定时器触发。frame_ticks=N（>=24）是每帧槽的 80/41 µs tick 数。
     * EN: Called after the START ACK has been accepted by the TX queue. This commits the
     *     prepared scan: preselected tick 0, 8 us establish, timer triggers on.
     *     frame_ticks = N (>=24) is the number of 80/41 us ticks per frame slot. */
    void (*scan_start)(void *ctx, uint8_t role, uint8_t mode, uint32_t frame_ticks,
                       uint32_t actual_mhz, uint8_t single, uint16_t sid);
    /* ZH: 停触发/DMA，并把引脚归安全空闲（幂等，主循环可调用）。
     * EN: Stop triggers/DMA and return pins to safe idle (idempotent, callable from main). */
    void (*scan_stop)(void *ctx, uint8_t reason);
    /* ZH: 丢弃该角色已排队（非在途）的 DATA 帧；返回丢弃数量。
     * EN: Drop queued (not in-flight) DATA frames for this role; return count discarded. */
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
    uint8_t  owner;         /* ZH: 角色编号或0。 EN: role or 0. */
    uint16_t sid;           /* ZH: 当前会话，0=无。 EN: current session, 0 = none. */
    uint16_t next_sid;
    uint8_t  mode;
    uint32_t requested_mhz;
    uint32_t actual_mhz;
    uint32_t frame_ticks;
    uint8_t  fault;         /* ZH: 最近停机原因；下一次成功 START 清除。 EN: last stop reason; cleared on next successful START. */
    uint8_t  ready;         /* ZH: 校准/时钟/供电已初始化。 EN: calibration/clock/supply initialised. */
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

    /* ZH: 温度缓存：status 取 PROTO_TEMP_*；仅 status==0 时 value/sample 有效。
     * EN: Temperature cache: status is PROTO_TEMP_*; value/sample are valid only when status==0. */
    uint8_t  temp_status;
    int16_t  temp_centi;
    uint32_t temp_sample_us;

    fw_dedupe_entry_t  dedupe[FW_DEDUPE_MAX];
    fw_retired_entry_t retired[FW_RETIRED_MAX];
    uint16_t retired_next;

    uint32_t now_us;

    /* ZH: F05：用于温度年龄锁存的 64 位扩展单调微秒时钟。每个带 now_us 的 API 调用
     *     (handle/tick/link/fault/slot) 都推进它；用 uint32 无符号差累加，故 71.6 min 的
     *     TIM2 回绕只会延伸 64 位时钟，不会让旧样本复活。
     * EN: F05: extended monotonic microsecond clock for temperature-age latching. Every API
     *     call that carries now_us (handle/tick/link/fault/slot) advances it; addition uses
     *     unsigned 32-bit differences, so the 71.6 min TIM2 wrap extends the 64-bit clock
     *     instead of reviving old samples. */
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

/* ZH: 送入来自指定物理接口的一帧 CRC 合法帧（role 1=USB，2=UART）。
 * EN: Feed one CRC-valid frame from the given physical interface (role 1=USB, 2=UART). */
void fw_core_handle_frame(fw_core_t *c, uint8_t role, const proto_frame_t *f, uint32_t now_us);
/* ZH: 由主循环周期调用：检查心跳超时。
 * EN: Call periodically from the main loop: heartbeat timeout check. */
void fw_core_tick(fw_core_t *c, uint32_t now_us);
/* ZH: USB reset/未配置/挂起/断开 => up=0；UART 没有链路事件。
 * EN: USB reset / unconfigured / suspend / disconnect => up=0. UART has no link event. */
void fw_core_link(fw_core_t *c, uint8_t role, int up, uint32_t now_us);
/* ZH: 用 FAULT 码强制停止活动会话（ADC/DMA 错误等）。
 * EN: Force-stop an active session with a FAULT code (ADC/DMA error, etc.). */
void fw_core_fault(fw_core_t *c, uint8_t fault, uint32_t now_us);

/* ZH: 一个完整采集的矩阵槽。valid=0 -> 整帧丢弃并 invalid_frame++；
 *     single START 在该帧入队后释放 owner。
 * EN: One complete acquired matrix slot. valid=0 -> whole frame discarded, invalid_frame++;
 *     for a single START, this releases ownership after the frame is queued. */
void fw_core_slot(fw_core_t *c, const uint16_t *codes, uint32_t frame_us,
                  int valid, uint32_t now_us);

/* ZH: 更新温度缓存（目标 ADC3 服务）。status=0 需要有效的 centi/sample。
 * EN: Update the temperature cache (target ADC3 service). status=0 needs valid centi/sample. */
void fw_core_temp_update(fw_core_t *c, uint8_t status, int16_t centi, uint32_t sample_us);

void fw_core_tx_done(fw_core_t *c, int is_data);
void fw_core_add_rx_crc_errors(fw_core_t *c, uint32_t n);
void fw_core_add_drop_tx(fw_core_t *c, uint32_t n);
void fw_core_set_ready(fw_core_t *c, int ready);

/* ZH: 计算离散调度器的实际速率；不可能时返回0。
 * EN: Compute the discrete scheduler actual rate; returns 0 when impossible. */
uint32_t fw_core_compute_actual_mhz(uint8_t mode, uint32_t requested_mhz,
                                    const fw_core_config_t *cfg, uint32_t *out_ticks);

#ifdef __cplusplus
}
#endif
#endif