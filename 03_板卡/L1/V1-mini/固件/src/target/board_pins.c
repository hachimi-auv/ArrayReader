#include "board_pins.h"
#include "stm32h7xx_hal.h"

const uint8_t l1_row_pe_pin[12] = {6u, 5u, 4u, 7u, 8u, 9u, 10u, 11u, 12u, 13u, 14u, 15u};
const uint8_t l1_col_adc_channel[12] = {18u, 3u, 7u, 19u, 4u, 8u, 9u, 5u, 17u, 15u, 14u, 16u};

static int8_t s_cur_row = -1;

int board_pin_map_selfcheck(void)
{
    static const uint8_t rows[12] = {6u, 5u, 4u, 7u, 8u, 9u, 10u, 11u, 12u, 13u, 14u, 15u};
    static const uint8_t chans[12] = {18u, 3u, 7u, 19u, 4u, 8u, 9u, 5u, 17u, 15u, 14u, 16u};
    unsigned i, j;
    for (i = 0; i < 12u; ++i) {
        if (l1_row_pe_pin[i] != rows[i] || l1_col_adc_channel[i] != chans[i]) return 0;
    }
    for (i = 0; i < 12u; ++i) {
        for (j = i + 1u; j < 12u; ++j) {
            if (l1_row_pe_pin[i] == l1_row_pe_pin[j]) return 0;
            if (l1_col_adc_channel[i] == l1_col_adc_channel[j]) return 0;
        }
    }
    return 1;
}

void board_early_safe_state(void)
{
    /* 时钟默认 HSI 64MHz，可在 SystemClock_Config 前访问 GPIO 寄存器 (RCC 复位值开)。 */
    RCC->AHB4ENR |= RCC_AHB4ENR_GPIOBEN | RCC_AHB4ENR_GPIODEN |
                    RCC_AHB4ENR_GPIOEEN | RCC_AHB4ENR_GPIOAEN |
                    RCC_AHB4ENR_GPIOCEN;
    (void)RCC->AHB4ENR;
    __DSB();

    /* 1) 先把 PB15 的输出锁存预置为高，再把模式从模拟/输入切成推挽输出。 */
    GPIOB->BSRR = (1u << L1_PB15_PIN);
    GPIOB->MODER = (GPIOB->MODER & ~(3u << (2u * L1_PB15_PIN))) |
                   (1u << (2u * L1_PB15_PIN));
    GPIOB->OSPEEDR = (GPIOB->OSPEEDR & ~(3u << (2u * L1_PB15_PIN))) |
                     (3u << (2u * L1_PB15_PIN));       /* very high, fast AFE_RST transitions */
    GPIOB->PUPDR = (GPIOB->PUPDR & ~(3u << (2u * L1_PB15_PIN)));

    /* 2) PE4..15 全低：先写 BSRR 清零锁存，再令它们为推挽输出。 */
    GPIOE->BSRR = (L1_ROW_PORT_MASK << 16);
    GPIOE->MODER = (GPIOE->MODER & 0x000000FFu) | 0x55555500u; /* PE4..15 = output */
    GPIOE->OSPEEDR &= ~0xFFFF0000u;
    GPIOE->PUPDR &= ~0xFFFF0000u;

    /* 3) PD8 = 低（VREF-）。 */
    GPIOD->BSRR = (1u << (L1_POL_PIN + 16u));
    GPIOD->MODER = (GPIOD->MODER & ~(3u << (2u * L1_POL_PIN))) |
                   (1u << (2u * L1_POL_PIN));
    GPIOD->OSPEEDR = (GPIOD->OSPEEDR & ~(3u << (2u * L1_POL_PIN))) |
                     (2u << (2u * L1_POL_PIN));

    s_cur_row = -1;
}

void board_gpio_init(void)
{
    GPIO_InitTypeDef g;

    /* 列 ADC 输入：模拟、无上下拉。 PA0..PA7 与 PC4/PC5/PB0/PB1。 */
    g.Mode = GPIO_MODE_ANALOG;
    g.Pull = GPIO_NOPULL;
    g.Speed = GPIO_SPEED_FREQ_LOW;
    g.Alternate = 0;
    g.Pin = 0x00FFu;     /* PA0..PA7 */
    HAL_GPIO_Init(GPIOA, &g);
    g.Pin = 0x0030u;     /* PC4, PC5 */
    HAL_GPIO_Init(GPIOC, &g);
    g.Pin = 0x0003u;     /* PB0, PB1 */
    HAL_GPIO_Init(GPIOB, &g);

    /* 确保行选择与 POL 仍是输出低。 */
    board_rows_clear();
    GPIOD->BSRR = (1u << (L1_POL_PIN + 16u));

    /* PB15 idle: GPIO 推挽输出高 (reset latch already high). */
    board_pb15_gpio_high();
}

void board_set_polarity(int positive)
{
    if (positive) GPIOD->BSRR = (1u << L1_POL_PIN);
    else          GPIOD->BSRR = (1u << (L1_POL_PIN + 16u));
}

void board_rows_clear(void)
{
    GPIOE->BSRR = (L1_ROW_PORT_MASK << 16);
    s_cur_row = -1;
}

void board_set_tick(uint8_t tick)
{
    uint8_t row = (uint8_t)(tick >> 1);
    int positive = ((tick & 1u) == 0u);
    if (row >= 12u) { board_rows_clear(); board_set_polarity(0); return; }
    /* 保持高复位期间：清旧行 -> 更新 POL -> 置目标行 (两个 BSRR 顺序写)。 */
    if (s_cur_row >= 0) {
        GPIOE->BSRR = (1u << (l1_row_pe_pin[(unsigned)s_cur_row] + 16u));
    }
    board_set_polarity(positive);
    GPIOE->BSRR = (1u << l1_row_pe_pin[row]);
    s_cur_row = (int8_t)row;
}

void board_pb15_gpio_high(void)
{
    /* 先预置 ODR=1，再切回 GPIO 输出；这样从 AF 切回时立即是高电平。 */
    GPIOB->BSRR = (1u << L1_PB15_PIN);
    GPIOB->MODER = (GPIOB->MODER & ~(3u << (2u * L1_PB15_PIN))) |
                   (1u << (2u * L1_PB15_PIN));
}

void board_pb15_to_tim1_ch3n(void)
{
    /* AFRH pin15 nibble = AF1 (TIM1_CH3N)。先配置 AFR，再切 AF 模式。 */
    GPIOB->AFR[1] = (GPIOB->AFR[1] & ~(0xFu << 28)) | (0x1u << 28);
    GPIOB->MODER = (GPIOB->MODER & ~(3u << (2u * L1_PB15_PIN))) |
                   (2u << (2u * L1_PB15_PIN));
}
