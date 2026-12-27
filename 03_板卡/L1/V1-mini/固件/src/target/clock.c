#include "clock.h"
#include "stm32h7xx_hal.h"
#include <string.h>

/* ZH: 时钟树（HSE 25 MHz 晶体，X322525MOB4SI）：
 *     PLL1：M=5 -> 5 MHz；N=160 -> 800 MHz VCO；P=2 -> SYSCLK 400 MHz；Q=4 -> 200 MHz（未用）。
 *     SYSCLK/1=400 MHz（CPU），HPRE=/2 -> HCLK 200 MHz，APB1/2/3/4=/2 -> 100 MHz；APB 定时器=200 MHz。
 *     PLL3：M=5 -> 5 MHz；N=96 -> 480 MHz VCO；Q=10 -> 48 MHz USB（固定）。PLL3_R 依硅版本（F02）：
 *       Rev Y（0x1003）：R=30 -> ADC 内核 16 MHz，模拟 /1 -> 有效 16 MHz。
 *       Rev V（0x2003）：R=15 -> ADC 内核 32 MHz，模拟 /2 -> 有效 16 MHz。
 *     ADC 预分频=/1（ADC_CLOCK_ASYNC_DIV1），16 位右对齐。
 *     USART1 内核=PCLK2=100 MHz。RNG=HSI48。
 *     Flash 等待：4 WS（VOS1，400 MHz）。
 * EN: Clock tree (HSE 25 MHz crystal, X322525MOB4SI):
 *     PLL1: M=5 -> 5 MHz; N=160 -> 800 MHz VCO; P=2 -> SYSCLK 400 MHz; Q=4 -> 200 MHz (unused).
 *     SYSCLK/1 = 400 MHz (CPU), HPRE=/2 -> HCLK 200 MHz, APB1/2/3/4=/2 -> 100 MHz; APB timers = 200 MHz.
 *     PLL3: M=5 -> 5 MHz; N=96 -> 480 MHz VCO; Q=10 -> 48 MHz USB (always). PLL3_R depends on silicon (F02):
 *       Rev Y (0x1003): R=30 -> ADC kernel 16 MHz, analog /1 -> effective 16 MHz.
 *       Rev V (0x2003): R=15 -> ADC kernel 32 MHz, analog /2 -> effective 16 MHz.
 *     ADC prescaler = /1 (ADC_CLOCK_ASYNC_DIV1), 16-bit right aligned.
 *     USART1 kernel = PCLK2 = 100 MHz. RNG = HSI48.
 *     Flash latency: 4 wait states (VOS1, 400 MHz).
 */
static uint32_t s_rev_id;
static uint32_t s_pll3r_div = 30u;
static uint32_t s_adc_kernel_hz;
static uint32_t s_adc_effective_hz;

uint32_t board_rev_id(void) { return s_rev_id; }
int board_rev_supported(void) { return adc_rev_clock_supported(s_rev_id); }
uint32_t board_pll3r_div(void) { return s_pll3r_div; }
uint32_t board_adc_kernel_hz(void) { return s_adc_kernel_hz; }
uint32_t board_adc_effective_hz(void) { return s_adc_effective_hz; }

int clock_init(void)
{
    RCC_OscInitTypeDef osc;
    RCC_ClkInitTypeDef clk;
    RCC_PeriphCLKInitTypeDef per;
    uint32_t rev = (uint32_t)(DBGMCU->IDCODE >> 16);
    uint32_t pll3r = adc_pll3r_div_for_rev(rev);

    s_rev_id = rev;
    s_pll3r_div = pll3r;
    s_adc_kernel_hz = 0u;
    s_adc_effective_hz = 0u;

    HAL_PWREx_ConfigSupply(PWR_LDO_SUPPLY);
    __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);
    while (!__HAL_PWR_GET_FLAG(PWR_FLAG_VOSRDY)) { __NOP(); }

    memset(&osc, 0, sizeof(osc));
    osc.OscillatorType = RCC_OSCILLATORTYPE_HSE | RCC_OSCILLATORTYPE_HSI48;
    osc.HSEState = RCC_HSE_ON;
    osc.HSI48State = RCC_HSI48_ON;
    osc.PLL.PLLState = RCC_PLL_ON;
    osc.PLL.PLLSource = RCC_PLLSOURCE_HSE;
    osc.PLL.PLLM = 5;
    osc.PLL.PLLN = 160;
    osc.PLL.PLLP = 2;
    osc.PLL.PLLQ = 4;
    osc.PLL.PLLR = 2;
    osc.PLL.PLLRGE = RCC_PLL1VCIRANGE_2;   /* ZH: 4-8 MHz 输入范围。 EN: 4-8 MHz input range. */
    osc.PLL.PLLVCOSEL = RCC_PLL1VCOWIDE;   /* ZH: VCO 192-836 MHz 宽范围。 EN: VCO wide range 192-836 MHz. */
    osc.PLL.PLLFRACN = 0;
    if (HAL_RCC_OscConfig(&osc) != HAL_OK) return -1;

    memset(&clk, 0, sizeof(clk));
    clk.ClockType = RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_PCLK1 |
                    RCC_CLOCKTYPE_PCLK2 | RCC_CLOCKTYPE_D1PCLK1 | RCC_CLOCKTYPE_D3PCLK1;
    clk.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
    clk.SYSCLKDivider = RCC_SYSCLK_DIV1;
    clk.AHBCLKDivider = RCC_HCLK_DIV2;
    clk.APB3CLKDivider = RCC_APB3_DIV2;
    clk.APB1CLKDivider = RCC_APB1_DIV2;
    clk.APB2CLKDivider = RCC_APB2_DIV2;
    clk.APB4CLKDivider = RCC_APB4_DIV2;
    if (HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_4) != HAL_OK) return -2;

    memset(&per, 0, sizeof(per));
    per.PeriphClockSelection = RCC_PERIPHCLK_ADC | RCC_PERIPHCLK_USB |
                               RCC_PERIPHCLK_USART1 | RCC_PERIPHCLK_RNG;
    per.AdcClockSelection = RCC_ADCCLKSOURCE_PLL3;      /* ZH: 来自 PLL3_R，依修订。 EN: PLL3_R, revision dependent. */
    per.UsbClockSelection = RCC_USBCLKSOURCE_PLL3;      /* ZH: PLL3_Q=48 MHz。 EN: PLL3_Q = 48 MHz. */
    per.Usart16ClockSelection = RCC_USART16CLKSOURCE_D2PCLK2; /* ZH: 100 MHz。 EN: 100 MHz. */
    per.RngClockSelection = RCC_RNGCLKSOURCE_HSI48;
    per.PLL3.PLL3M = 5;
    per.PLL3.PLL3N = 96;
    per.PLL3.PLL3P = 2;
    per.PLL3.PLL3Q = 10;
    per.PLL3.PLL3R = pll3r;                            /* ZH: Y:30->16MHz；V:15->32MHz/2。 EN: Y:30 ->16MHz; V:15 ->32MHz/2. */
    per.PLL3.PLL3RGE = RCC_PLL3VCIRANGE_2;
    per.PLL3.PLL3VCOSEL = RCC_PLL3VCOWIDE;
    per.PLL3.PLL3FRACN = 0;
    if (HAL_RCCEx_PeriphCLKConfig(&per) != HAL_OK) return -3;

    s_adc_kernel_hz = 480000000u / pll3r;              /* ZH: PLL3 VCO 480 MHz / R。 EN: PLL3 VCO 480 MHz / R. */
    s_adc_effective_hz = adc_effective_hz_for_rev(rev, s_adc_kernel_hz);

    SystemCoreClockUpdate();
    return 0;
}

void board_read_uid(uint8_t uid[12])
{
    /* ZH: STM32H743 96 位 UID，地址 0x1FF1E800，低地址到高地址，原始小端字节序。
     * EN: STM32H743 96-bit UID at 0x1FF1E800, low address to high address, raw little-endian. */
    const volatile uint8_t *p = (const volatile uint8_t *)0x1FF1E800UL;
    unsigned i;
    for (i = 0; i < 12u; ++i) uid[i] = p[i];
}

uint32_t board_rand32(void)
{
    RNG_HandleTypeDef hrng;
    uint32_t value = 0u;
    __HAL_RCC_RNG_CLK_ENABLE();
    memset(&hrng, 0, sizeof(hrng));
    hrng.Instance = RNG;
    if (HAL_RNG_Init(&hrng) != HAL_OK) return 0u;
    if (HAL_RNG_GenerateRandomNumber(&hrng, &value) != HAL_OK) value = 0u;
    (void)HAL_RNG_DeInit(&hrng);
    return value;
}