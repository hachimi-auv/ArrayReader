/* ZH: USB2 = U33 CH340X = USART1，PA9(TX)/PA10(RX)，AF7，115200 8N1，无流控。
 * EN: USB2 = U33 CH340X = USART1 PA9(TX)/PA10(RX), AF7, 115200 8N1, no flow control. */
#include "serial.h"
#include "stm32h7xx_hal.h"
#include <string.h>

#define UART_RX_RING 512u
static UART_HandleTypeDef huart1;
static uint8_t s_rx_byte;
static volatile uint8_t s_rx_ring[UART_RX_RING];
static volatile uint16_t s_rx_head, s_rx_tail;
static volatile uint8_t s_tx_done;
static volatile uint8_t s_tx_active;

int uart1_init(void)
{
    GPIO_InitTypeDef g;
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_USART1_CLK_ENABLE();

    memset(&g, 0, sizeof(g));
    g.Pin = GPIO_PIN_9 | GPIO_PIN_10;
    g.Mode = GPIO_MODE_AF_PP;
    g.Pull = GPIO_PULLUP;          /* ZH: RX空闲高，TX推挽。 EN: RX idles high; TX is push-pull. */
    g.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
    g.Alternate = GPIO_AF7_USART1;
    HAL_GPIO_Init(GPIOA, &g);

    memset(&huart1, 0, sizeof(huart1));
    huart1.Instance = USART1;
    huart1.Init.BaudRate = 115200;
    huart1.Init.WordLength = UART_WORDLENGTH_8B;
    huart1.Init.StopBits = UART_STOPBITS_1;
    huart1.Init.Parity = UART_PARITY_NONE;
    huart1.Init.Mode = UART_MODE_TX_RX;
    huart1.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart1.Init.OverSampling = UART_OVERSAMPLING_16;
    huart1.Init.OneBitSampling = UART_ONE_BIT_SAMPLE_DISABLE;
    huart1.Init.ClockPrescaler = UART_PRESCALER_DIV1;
    huart1.AdvancedInit.AdvFeatureInit = UART_ADVFEATURE_NO_INIT;
    if (HAL_UART_Init(&huart1) != HAL_OK) return 0;

    HAL_NVIC_SetPriority(USART1_IRQn, 5, 0);
    HAL_NVIC_EnableIRQ(USART1_IRQn);
    s_rx_head = s_rx_tail = 0u;
    s_tx_active = 0u; s_tx_done = 0u;
    return HAL_UART_Receive_IT(&huart1, &s_rx_byte, 1) == HAL_OK;
}

int uart1_read_byte(uint8_t *b)
{
    if (s_rx_head == s_rx_tail) return 0;
    *b = s_rx_ring[s_rx_tail];
    s_rx_tail = (uint16_t)((s_rx_tail + 1u) % UART_RX_RING);
    return 1;
}

int uart1_tx_start(const uint8_t *buf, uint16_t len)
{
    if (s_tx_active) return 0;
    s_tx_done = 0u;
    s_tx_active = 1u;
    if (HAL_UART_Transmit_IT(&huart1, (uint8_t *)buf, len) != HAL_OK) {
        s_tx_active = 0u;
        return 0;
    }
    return 1;
}

int uart1_tx_busy(void) { return s_tx_active; }

int uart1_tx_take_done(void)
{
    if (s_tx_done) { s_tx_done = 0u; return 1; }
    return 0;
}

void uart1_tx_abort(void)
{
    if (s_tx_active) {
        (void)HAL_UART_AbortTransmit(&huart1);
        s_tx_active = 0u;
        s_tx_done = 1u;
    }
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *h)
{
    uint16_t next;
    if (h != &huart1) return;
    next = (uint16_t)((s_rx_head + 1u) % UART_RX_RING);
    if (next != s_rx_tail) {
        s_rx_ring[s_rx_head] = s_rx_byte;
        s_rx_head = next;
    }
    (void)HAL_UART_Receive_IT(&huart1, &s_rx_byte, 1);
}

void HAL_UART_TxCpltCallback(UART_HandleTypeDef *h)
{
    if (h == &huart1) { s_tx_active = 0u; s_tx_done = 1u; }
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *h)
{
    if (h == &huart1) {
        __HAL_UART_CLEAR_OREFLAG(h);
        (void)HAL_UART_Receive_IT(&huart1, &s_rx_byte, 1);
    }
}

void USART1_IRQHandler(void) { HAL_UART_IRQHandler(&huart1); }