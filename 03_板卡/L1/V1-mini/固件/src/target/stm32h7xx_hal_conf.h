/* ZH: 本文件是 ST stm32h7xx_hal_conf_template.h 配置模板的工程副本，只改配置值；下面 ST 的版权/许可头原样保留，属第三方原文例外。
 *     ZH 注释是本工程为可维护性补充的中文说明；EN 保留原模板注释文字。
 * EN: Project copy of ST's stm32h7xx_hal_conf_template.h; configuration values only.
 *     The ST copyright/licence header below is kept verbatim as a third-party-original exception. */
/**
  ******************************************************************************
  * @file    stm32h7xx_hal_conf_template.h
  * @author  MCD Application Team
  * @brief   HAL configuration template file.
  *          This file should be copied to the application folder and renamed
  *          to stm32h7xx_hal_conf.h.
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2017 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */

/* ZH: 防止递归包含。 EN: Define to prevent recursive inclusion ------------------------------------- */
#ifndef STM32H7xx_HAL_CONF_H
#define STM32H7xx_HAL_CONF_H

#ifdef __cplusplus
 extern "C" {
#endif

/* ZH: 导出类型。 EN: Exported types ------------------------------------------------------------ */
/* ZH: 导出常量。 EN: Exported constants -------------------------------------------------------- */

/* ZH: 模块选择。 EN: ########################## Module Selection ############################## */
/* ZH: HAL 驱动使用的模块列表。 EN: * @brief This is the list of modules to be used in the HAL driver */
#define HAL_MODULE_ENABLED
#define HAL_ADC_MODULE_ENABLED
/* #define HAL_CEC_MODULE_ENABLED */
/* #define HAL_COMP_MODULE_ENABLED */
/* #define HAL_CORDIC_MODULE_ENABLED */
#define HAL_CORTEX_MODULE_ENABLED
/* #define HAL_CRC_MODULE_ENABLED */
/* #define HAL_CRYP_MODULE_ENABLED */
/* #define HAL_DAC_MODULE_ENABLED */
/* #define HAL_DCMI_MODULE_ENABLED */
/* #define HAL_DFSDM_MODULE_ENABLED */
#define HAL_DMA_MODULE_ENABLED
/* #define HAL_DMA2D_MODULE_ENABLED */
/* #define HAL_DTS_MODULE_ENABLED */
/* #define HAL_DSI_MODULE_ENABLED */
/* #define HAL_ETH_MODULE_ENABLED */
/* #define HAL_ETH_LEGACY_MODULE_ENABLED */
#define HAL_EXTI_MODULE_ENABLED
/* #define HAL_FDCAN_MODULE_ENABLED */
#define HAL_FLASH_MODULE_ENABLED
/* #define HAL_GFXMMU_MODULE_ENABLED */
/* #define HAL_FMAC_MODULE_ENABLED */
#define HAL_GPIO_MODULE_ENABLED
/* #define HAL_HASH_MODULE_ENABLED */
/* #define HAL_HCD_MODULE_ENABLED */
/* #define HAL_HRTIM_MODULE_ENABLED */
/* #define HAL_HSEM_MODULE_ENABLED */
/* #define HAL_I2C_MODULE_ENABLED */
/* #define HAL_I2S_MODULE_ENABLED */
/* #define HAL_IRDA_MODULE_ENABLED */
#define HAL_IWDG_MODULE_ENABLED
/* #define HAL_JPEG_MODULE_ENABLED */
/* #define HAL_LPTIM_MODULE_ENABLED */
/* #define HAL_LTDC_MODULE_ENABLED */
/* #define HAL_MDIOS_MODULE_ENABLED */
/* #define HAL_MDMA_MODULE_ENABLED */
/* #define HAL_MMC_MODULE_ENABLED */
/* #define HAL_NAND_MODULE_ENABLED */
/* #define HAL_NOR_MODULE_ENABLED */
/* #define HAL_OPAMP_MODULE_ENABLED */
/* #define HAL_OSPI_MODULE_ENABLED */
/* #define HAL_OTFDEC_MODULE_ENABLED */
#define HAL_PCD_MODULE_ENABLED
#define HAL_PWR_MODULE_ENABLED
/* #define HAL_PSSI_MODULE_ENABLED */
/* #define HAL_QSPI_MODULE_ENABLED */
/* #define HAL_RAMECC_MODULE_ENABLED */
#define HAL_RCC_MODULE_ENABLED
#define HAL_RNG_MODULE_ENABLED
/* #define HAL_RTC_MODULE_ENABLED */
/* #define HAL_SAI_MODULE_ENABLED */
/* #define HAL_SD_MODULE_ENABLED */
/* #define HAL_SDIO_MODULE_ENABLED */
/* #define HAL_SDRAM_MODULE_ENABLED */
/* #define HAL_SMARTCARD_MODULE_ENABLED */
/* #define HAL_SMBUS_MODULE_ENABLED */
/* #define HAL_SPDIFRX_MODULE_ENABLED */
/* #define HAL_SPI_MODULE_ENABLED */
/* #define HAL_SRAM_MODULE_ENABLED */
/* #define HAL_SWPMI_MODULE_ENABLED */
#define HAL_TIM_MODULE_ENABLED
#define HAL_UART_MODULE_ENABLED
/* #define HAL_USART_MODULE_ENABLED */
/* #define HAL_WWDG_MODULE_ENABLED */

/* ZH: 振荡器值适配。 EN: ########################## Oscillator Values adaptation #################### */
/* ZH: 调整应用所用的外部高速振荡器(HSE)值。RCC HAL 模块用它计算系统频率（HSE 直接或经 PLL 作为系统时钟源时）。 EN: * @brief Adjust the value of External High Speed oscillator (HSE) used in your application. * This value is used by the RCC HAL module to compute the system frequency * (when HSE is used as system clock source, directly or through the PLL). */
#if !defined  (HSE_VALUE)
#define HSE_VALUE    (25000000UL) /* ZH: 外部振荡器频率值，单位 Hz。 EN: !< Value of the External oscillator in Hz */
#endif /* HSE_VALUE */

#if !defined  (HSE_STARTUP_TIMEOUT)
  #define HSE_STARTUP_TIMEOUT    (100UL)   /* ZH: HSE 启动超时，单位 ms。 EN: !< Time out for HSE start up, in ms */
#endif /* HSE_STARTUP_TIMEOUT */

/* ZH: 内部振荡器(CSI)默认值；这是复位后的默认 CSI 值。 EN: * @brief Internal oscillator (CSI) default value. * This value is the default CSI value after Reset. */
#if !defined  (CSI_VALUE)
  #define CSI_VALUE    (4000000UL) /* ZH: 内部振荡器频率值，单位 Hz。 EN: !< Value of the Internal oscillator in Hz */
#endif /* CSI_VALUE */

/* ZH: 内部高速振荡器(HSI)值。RCC HAL 模块用它计算系统频率（HSI 直接或经 PLL 作为系统时钟源时）。 EN: * @brief Internal High Speed oscillator (HSI) value. * This value is used by the RCC HAL module to compute the system frequency * (when HSI is used as system clock source, directly or through the PLL). */
#if !defined  (HSI_VALUE)
  #define HSI_VALUE    (64000000UL) /* ZH: 内部振荡器频率值，单位 Hz。 EN: !< Value of the Internal oscillator in Hz */
#endif /* HSI_VALUE */

/* ZH: 外部低速振荡器(LSE)值。UART、RTC HAL 模块用它计算系统频率。 EN: * @brief External Low Speed oscillator (LSE) value. * This value is used by the UART, RTC HAL module to compute the system frequency */
#if !defined  (LSE_VALUE)
  #define LSE_VALUE    (32768UL) /* ZH: 外部振荡器频率值，单位 Hz。 EN: !< Value of the External oscillator in Hz */
#endif /* LSE_VALUE */


#if !defined  (LSE_STARTUP_TIMEOUT)
  #define LSE_STARTUP_TIMEOUT    (5000UL)   /* ZH: LSE 启动超时，单位 ms。 EN: !< Time out for LSE start up, in ms */
#endif /* LSE_STARTUP_TIMEOUT */

#if !defined  (LSI_VALUE)
  #define LSI_VALUE  (32000UL)              /*!< ZH: LSI 典型频率值，单位 Hz。 EN: LSI Typical Value in Hz. */
#endif /* LSI_VALUE */                      /* ZH: 内部低速振荡器频率典型值，单位 Hz；实际值会随电压与温度变化。 EN: !< Value of the Internal Low Speed oscillator in Hz The real value may vary depending on the variations in voltage and temperature. */

/* ZH: I2S 外设的外部时钟源。I2S HAL 模块用它计算 I2S 时钟源频率；该源经 I2S_CKIN 引脚直接输入。 EN: * @brief External clock source for I2S peripheral * This value is used by the I2S HAL module to compute the I2S clock source * frequency, this source is inserted directly through I2S_CKIN pad. */
#if !defined  (EXTERNAL_CLOCK_VALUE)
  #define EXTERNAL_CLOCK_VALUE    12288000UL /* ZH: 外部时钟值，单位 Hz。 EN: !< Value of the External clock in Hz */
#endif /* EXTERNAL_CLOCK_VALUE */

/* ZH: 提示：若要每次换 HSE 都不改本文件，可在工具链编译器预处理宏中定义 HSE 值。 EN: Tip: To avoid modifying this file each time you need to use different HSE, === you can define the HSE value in your toolchain compiler preprocessor. */

/* ZH: 系统配置。 EN: ########################### System Configuration ######################### */
/* ZH: HAL 系统配置段。 EN: * @brief This is the HAL system configuration section */
#define  VDD_VALUE                    (3300UL) /*!< ZH: VDD 值，单位 mV。 EN: Value of VDD in mv. */
#define  TICK_INT_PRIORITY            (0x0FUL) /*!< ZH: tick 中断优先级。 EN: tick interrupt priority. */
#define  USE_RTOS                     0
#define  USE_SD_TRANSCEIVER           0U       /*!< ZH: 是否使用 uSD 收发器。 EN: use uSD Transceiver. */
#define  USE_SPI_CRC                  1U       /*!< ZH: 是否在 SPI 中使用 CRC。 EN: use CRC in SPI. */
#define  USE_FLASH_ECC                0U       /* ZH: 在 FLASH 中启用 ECC 错误管理。 EN: !< use ECC error management in FLASH */
#define  USE_SDIO_TRANSCEIVER         0U       /*!< ZH: 是否使用 SDIO 收发器。 EN: use SDIO Transceiver. */
#define  SDIO_MAX_IO_NUMBER           7U       /* ZH: SDIO 设备支持的最大 IO 数。 EN: !< SDIO device support maximum IO number */

#define  USE_HAL_ADC_REGISTER_CALLBACKS     0U /* ZH: 禁用 ADC 寄存器回调。 EN: ADC register callback disabled */
#define  USE_HAL_CEC_REGISTER_CALLBACKS     0U /* ZH: 禁用 CEC 寄存器回调。 EN: CEC register callback disabled */
#define  USE_HAL_COMP_REGISTER_CALLBACKS    0U /* ZH: 禁用 COMP 寄存器回调。 EN: COMP register callback disabled */
#define  USE_HAL_CORDIC_REGISTER_CALLBACKS  0U /* ZH: 禁用 CORDIC 寄存器回调。 EN: CORDIC register callback disabled */ 
#define  USE_HAL_CRYP_REGISTER_CALLBACKS    0U /* ZH: 禁用 CRYP 寄存器回调。 EN: CRYP register callback disabled */
#define  USE_HAL_DAC_REGISTER_CALLBACKS     0U /* ZH: 禁用 DAC 寄存器回调。 EN: DAC register callback disabled */
#define  USE_HAL_DCMI_REGISTER_CALLBACKS    0U /* ZH: 禁用 DCMI 寄存器回调。 EN: DCMI register callback disabled */
#define  USE_HAL_DFSDM_REGISTER_CALLBACKS   0U /* ZH: 禁用 DFSDM 寄存器回调。 EN: DFSDM register callback disabled */
#define  USE_HAL_DMA2D_REGISTER_CALLBACKS   0U /* ZH: 禁用 DMA2D 寄存器回调。 EN: DMA2D register callback disabled */
#define  USE_HAL_DSI_REGISTER_CALLBACKS     0U /* ZH: 禁用 DSI 寄存器回调。 EN: DSI register callback disabled */
#define  USE_HAL_DTS_REGISTER_CALLBACKS     0U /* ZH: 禁用 DTS 寄存器回调。 EN: DTS register callback disabled */
#define  USE_HAL_ETH_REGISTER_CALLBACKS     0U /* ZH: 禁用 ETH 寄存器回调。 EN: ETH register callback disabled */
#define  USE_HAL_FDCAN_REGISTER_CALLBACKS   0U /* ZH: 禁用 FDCAN 寄存器回调。 EN: FDCAN register callback disabled */
#define  USE_HAL_FMAC_REGISTER_CALLBACKS    0U /* ZH: 禁用 FMAC 寄存器回调。 EN: FMAC register callback disabled */ 
#define  USE_HAL_NAND_REGISTER_CALLBACKS    0U /* ZH: 禁用 NAND 寄存器回调。 EN: NAND register callback disabled */
#define  USE_HAL_NOR_REGISTER_CALLBACKS     0U /* ZH: 禁用 NOR 寄存器回调。 EN: NOR register callback disabled */
#define  USE_HAL_SDRAM_REGISTER_CALLBACKS   0U /* ZH: 禁用 SDRAM 寄存器回调。 EN: SDRAM register callback disabled */
#define  USE_HAL_SRAM_REGISTER_CALLBACKS    0U /* ZH: 禁用 SRAM 寄存器回调。 EN: SRAM register callback disabled */
#define  USE_HAL_HASH_REGISTER_CALLBACKS    0U /* ZH: 禁用 HASH 寄存器回调。 EN: HASH register callback disabled */
#define  USE_HAL_HCD_REGISTER_CALLBACKS     0U /* ZH: 禁用 HCD 寄存器回调。 EN: HCD register callback disabled */
#define  USE_HAL_GFXMMU_REGISTER_CALLBACKS  0U /* ZH: 禁用 GFXMMU 寄存器回调。 EN: GFXMMU register callback disabled */
#define  USE_HAL_HRTIM_REGISTER_CALLBACKS   0U /* ZH: 禁用 HRTIM 寄存器回调。 EN: HRTIM register callback disabled */
#define  USE_HAL_I2C_REGISTER_CALLBACKS     0U /* ZH: 禁用 I2C 寄存器回调。 EN: I2C register callback disabled */
#define  USE_HAL_I2S_REGISTER_CALLBACKS     0U /* ZH: 禁用 I2S 寄存器回调。 EN: I2S register callback disabled */
#define  USE_HAL_IRDA_REGISTER_CALLBACKS    0U /* ZH: 禁用 IRDA 寄存器回调。 EN: IRDA register callback disabled */
#define  USE_HAL_JPEG_REGISTER_CALLBACKS    0U /* ZH: 禁用 JPEG 寄存器回调。 EN: JPEG register callback disabled */
#define  USE_HAL_LPTIM_REGISTER_CALLBACKS   0U /* ZH: 禁用 LPTIM 寄存器回调。 EN: LPTIM register callback disabled */
#define  USE_HAL_LTDC_REGISTER_CALLBACKS    0U /* ZH: 禁用 LTDC 寄存器回调。 EN: LTDC register callback disabled */
#define  USE_HAL_MDIOS_REGISTER_CALLBACKS   0U /* ZH: 禁用 MDIO 寄存器回调。 EN: MDIO register callback disabled */
#define  USE_HAL_MMC_REGISTER_CALLBACKS     0U /* ZH: 禁用 MMC 寄存器回调。 EN: MMC register callback disabled */
#define  USE_HAL_OPAMP_REGISTER_CALLBACKS   0U /* ZH: 禁用 MDIO 寄存器回调。 EN: MDIO register callback disabled */
#define  USE_HAL_OSPI_REGISTER_CALLBACKS    0U /* ZH: 禁用 OSPI 寄存器回调。 EN: OSPI register callback disabled */
#define  USE_HAL_OTFDEC_REGISTER_CALLBACKS  0U /* ZH: 禁用 OTFDEC 寄存器回调。 EN: OTFDEC register callback disabled */
#define  USE_HAL_PCD_REGISTER_CALLBACKS     0U /* ZH: 禁用 PCD 寄存器回调。 EN: PCD register callback disabled */
#define  USE_HAL_QSPI_REGISTER_CALLBACKS    0U /* ZH: 禁用 QSPI 寄存器回调。 EN: QSPI register callback disabled */
#define  USE_HAL_RNG_REGISTER_CALLBACKS     0U /* ZH: 禁用 RNG 寄存器回调。 EN: RNG register callback disabled */
#define  USE_HAL_RTC_REGISTER_CALLBACKS     0U /* ZH: 禁用 RTC 寄存器回调。 EN: RTC register callback disabled */
#define  USE_HAL_SAI_REGISTER_CALLBACKS     0U /* ZH: 禁用 SAI 寄存器回调。 EN: SAI register callback disabled */
#define  USE_HAL_SD_REGISTER_CALLBACKS      0U /* ZH: 禁用 SD 寄存器回调。 EN: SD register callback disabled */
#define  USE_HAL_SDIO_REGISTER_CALLBACKS    0U /* ZH: 禁用 SDIO 寄存器回调。 EN: SDIO register callback disabled */
#define  USE_HAL_SMARTCARD_REGISTER_CALLBACKS  0U /* ZH: 禁用 SMARTCARD 寄存器回调。 EN: SMARTCARD register callback disabled */
#define  USE_HAL_SPDIFRX_REGISTER_CALLBACKS 0U /* ZH: 禁用 SPDIFRX 寄存器回调。 EN: SPDIFRX register callback disabled */
#define  USE_HAL_SMBUS_REGISTER_CALLBACKS   0U /* ZH: 禁用 SMBUS 寄存器回调。 EN: SMBUS register callback disabled */
#define  USE_HAL_SPI_REGISTER_CALLBACKS     0U /* ZH: 禁用 SPI 寄存器回调。 EN: SPI register callback disabled */
#define  USE_HAL_SWPMI_REGISTER_CALLBACKS   0U /* ZH: 禁用 SWPMI 寄存器回调。 EN: SWPMI register callback disabled */
#define  USE_HAL_TIM_REGISTER_CALLBACKS     0U /* ZH: 禁用 TIM 寄存器回调。 EN: TIM register callback disabled */
#define  USE_HAL_UART_REGISTER_CALLBACKS    0U /* ZH: 禁用 UART 寄存器回调。 EN: UART register callback disabled */
#define  USE_HAL_USART_REGISTER_CALLBACKS   0U /* ZH: 禁用 USART 寄存器回调。 EN: USART register callback disabled */
#define  USE_HAL_WWDG_REGISTER_CALLBACKS    0U /* ZH: 禁用 WWDG 寄存器回调。 EN: WWDG register callback disabled */

/* ZH: 以太网配置。 EN: ########################### Ethernet Configuration ######################### */
#define ETH_TX_DESC_CNT         4U  /* ZH: 以太网 Tx DMA 描述符数量。 EN: number of Ethernet Tx DMA descriptors */
#define ETH_RX_DESC_CNT         4U  /* ZH: 以太网 Rx DMA 描述符数量。 EN: number of Ethernet Rx DMA descriptors */

#define ETH_MAC_ADDR0    (0x02UL)
#define ETH_MAC_ADDR1    (0x00UL)
#define ETH_MAC_ADDR2    (0x00UL)
#define ETH_MAC_ADDR3    (0x00UL)
#define ETH_MAC_ADDR4    (0x00UL)
#define ETH_MAC_ADDR5    (0x00UL)

/* ZH: 断言选择。 EN: ########################## Assert Selection ############################## */
/* ZH: 取消下一行注释以展开 HAL 驱动代码中的 assert_param 宏。 EN: * @brief Uncomment the line below to expanse the "assert_param" macro in the * HAL drivers code */
/* #define USE_FULL_ASSERT    1 */


/* ZH: 包含。 EN: Includes ------------------------------------------------------------------ */
/* ZH: 包含模块的头文件。 EN: * @brief Include module's header file */

#ifdef HAL_RCC_MODULE_ENABLED
  #include "stm32h7xx_hal_rcc.h"
#endif /* HAL_RCC_MODULE_ENABLED */

#ifdef HAL_GPIO_MODULE_ENABLED
  #include "stm32h7xx_hal_gpio.h"
#endif /* HAL_GPIO_MODULE_ENABLED */

#ifdef HAL_DMA_MODULE_ENABLED
  #include "stm32h7xx_hal_dma.h"
#endif /* HAL_DMA_MODULE_ENABLED */

#ifdef HAL_MDMA_MODULE_ENABLED
 #include "stm32h7xx_hal_mdma.h"
#endif /* HAL_MDMA_MODULE_ENABLED */

#ifdef HAL_HASH_MODULE_ENABLED
  #include "stm32h7xx_hal_hash.h"
#endif /* HAL_HASH_MODULE_ENABLED */

#ifdef HAL_DCMI_MODULE_ENABLED
  #include "stm32h7xx_hal_dcmi.h"
#endif /* HAL_DCMI_MODULE_ENABLED */

#ifdef HAL_DMA2D_MODULE_ENABLED
  #include "stm32h7xx_hal_dma2d.h"
#endif /* HAL_DMA2D_MODULE_ENABLED */

#ifdef HAL_DSI_MODULE_ENABLED
  #include "stm32h7xx_hal_dsi.h"
#endif /* HAL_DSI_MODULE_ENABLED */

#ifdef HAL_DFSDM_MODULE_ENABLED
  #include "stm32h7xx_hal_dfsdm.h"
#endif /* HAL_DFSDM_MODULE_ENABLED */

#ifdef HAL_DTS_MODULE_ENABLED
 #include "stm32h7xx_hal_dts.h"
#endif /* HAL_DTS_MODULE_ENABLED */

#ifdef HAL_ETH_MODULE_ENABLED
  #include "stm32h7xx_hal_eth.h"
#endif /* HAL_ETH_MODULE_ENABLED */

#ifdef HAL_ETH_LEGACY_MODULE_ENABLED
  #include "stm32h7xx_hal_eth_legacy.h"
#endif /* HAL_ETH_LEGACY_MODULE_ENABLED */

#ifdef HAL_EXTI_MODULE_ENABLED
  #include "stm32h7xx_hal_exti.h"
#endif /* HAL_EXTI_MODULE_ENABLED */

#ifdef HAL_CORTEX_MODULE_ENABLED
  #include "stm32h7xx_hal_cortex.h"
#endif /* HAL_CORTEX_MODULE_ENABLED */

#ifdef HAL_ADC_MODULE_ENABLED
  #include "stm32h7xx_hal_adc.h"
#endif /* HAL_ADC_MODULE_ENABLED */

#ifdef HAL_FDCAN_MODULE_ENABLED
  #include "stm32h7xx_hal_fdcan.h"
#endif /* HAL_FDCAN_MODULE_ENABLED */

#ifdef HAL_CEC_MODULE_ENABLED
  #include "stm32h7xx_hal_cec.h"
#endif /* HAL_CEC_MODULE_ENABLED */

#ifdef HAL_COMP_MODULE_ENABLED
  #include "stm32h7xx_hal_comp.h"
#endif /* HAL_COMP_MODULE_ENABLED */

#ifdef HAL_CORDIC_MODULE_ENABLED
  #include "stm32h7xx_hal_cordic.h"
#endif /* HAL_CORDIC_MODULE_ENABLED */

#ifdef HAL_CRC_MODULE_ENABLED
  #include "stm32h7xx_hal_crc.h"
#endif /* HAL_CRC_MODULE_ENABLED */

#ifdef HAL_CRYP_MODULE_ENABLED
  #include "stm32h7xx_hal_cryp.h"
#endif /* HAL_CRYP_MODULE_ENABLED */

#ifdef HAL_DAC_MODULE_ENABLED
  #include "stm32h7xx_hal_dac.h"
#endif /* HAL_DAC_MODULE_ENABLED */

#ifdef HAL_FLASH_MODULE_ENABLED
  #include "stm32h7xx_hal_flash.h"
#endif /* HAL_FLASH_MODULE_ENABLED */

#ifdef HAL_GFXMMU_MODULE_ENABLED
  #include "stm32h7xx_hal_gfxmmu.h"
#endif /* HAL_GFXMMU_MODULE_ENABLED */

#ifdef HAL_FMAC_MODULE_ENABLED
  #include "stm32h7xx_hal_fmac.h"
#endif /* HAL_FMAC_MODULE_ENABLED */

#ifdef HAL_HRTIM_MODULE_ENABLED
  #include "stm32h7xx_hal_hrtim.h"
#endif /* HAL_HRTIM_MODULE_ENABLED */

#ifdef HAL_HSEM_MODULE_ENABLED
  #include "stm32h7xx_hal_hsem.h"
#endif /* HAL_HSEM_MODULE_ENABLED */

#ifdef HAL_SRAM_MODULE_ENABLED
  #include "stm32h7xx_hal_sram.h"
#endif /* HAL_SRAM_MODULE_ENABLED */

#ifdef HAL_NOR_MODULE_ENABLED
  #include "stm32h7xx_hal_nor.h"
#endif /* HAL_NOR_MODULE_ENABLED */

#ifdef HAL_NAND_MODULE_ENABLED
  #include "stm32h7xx_hal_nand.h"
#endif /* HAL_NAND_MODULE_ENABLED */

#ifdef HAL_I2C_MODULE_ENABLED
 #include "stm32h7xx_hal_i2c.h"
#endif /* HAL_I2C_MODULE_ENABLED */

#ifdef HAL_I2S_MODULE_ENABLED
 #include "stm32h7xx_hal_i2s.h"
#endif /* HAL_I2S_MODULE_ENABLED */

#ifdef HAL_IWDG_MODULE_ENABLED
 #include "stm32h7xx_hal_iwdg.h"
#endif /* HAL_IWDG_MODULE_ENABLED */

#ifdef HAL_JPEG_MODULE_ENABLED
 #include "stm32h7xx_hal_jpeg.h"
#endif /* HAL_JPEG_MODULE_ENABLED */

#ifdef HAL_MDIOS_MODULE_ENABLED
 #include "stm32h7xx_hal_mdios.h"
#endif /* HAL_MDIOS_MODULE_ENABLED */

#ifdef HAL_MMC_MODULE_ENABLED
 #include "stm32h7xx_hal_mmc.h"
#endif /* HAL_MMC_MODULE_ENABLED */

#ifdef HAL_LPTIM_MODULE_ENABLED
#include "stm32h7xx_hal_lptim.h"
#endif /* HAL_LPTIM_MODULE_ENABLED */

#ifdef HAL_LTDC_MODULE_ENABLED
#include "stm32h7xx_hal_ltdc.h"
#endif /* HAL_LTDC_MODULE_ENABLED */

#ifdef HAL_OPAMP_MODULE_ENABLED
#include "stm32h7xx_hal_opamp.h"
#endif /* HAL_OPAMP_MODULE_ENABLED */

#ifdef HAL_OSPI_MODULE_ENABLED
 #include "stm32h7xx_hal_ospi.h"
#endif /* HAL_OSPI_MODULE_ENABLED */

#ifdef HAL_OTFDEC_MODULE_ENABLED
#include "stm32h7xx_hal_otfdec.h"
#endif /* HAL_OTFDEC_MODULE_ENABLED */

#ifdef HAL_PSSI_MODULE_ENABLED
 #include "stm32h7xx_hal_pssi.h"
#endif /* HAL_PSSI_MODULE_ENABLED */

#ifdef HAL_PWR_MODULE_ENABLED
 #include "stm32h7xx_hal_pwr.h"
#endif /* HAL_PWR_MODULE_ENABLED */

#ifdef HAL_QSPI_MODULE_ENABLED
 #include "stm32h7xx_hal_qspi.h"
#endif /* HAL_QSPI_MODULE_ENABLED */

#ifdef HAL_RAMECC_MODULE_ENABLED
 #include "stm32h7xx_hal_ramecc.h"
#endif /* HAL_RAMECC_MODULE_ENABLED */

#ifdef HAL_RNG_MODULE_ENABLED
 #include "stm32h7xx_hal_rng.h"
#endif /* HAL_RNG_MODULE_ENABLED */

#ifdef HAL_RTC_MODULE_ENABLED
 #include "stm32h7xx_hal_rtc.h"
#endif /* HAL_RTC_MODULE_ENABLED */

#ifdef HAL_SAI_MODULE_ENABLED
 #include "stm32h7xx_hal_sai.h"
#endif /* HAL_SAI_MODULE_ENABLED */

#ifdef HAL_SD_MODULE_ENABLED
 #include "stm32h7xx_hal_sd.h"
#endif /* HAL_SD_MODULE_ENABLED */

#ifdef HAL_SDIO_MODULE_ENABLED
#include "stm32h7xx_hal_sdio.h"
#endif /* HAL_SDIO_MODULE_ENABLED */

#ifdef HAL_SDRAM_MODULE_ENABLED
 #include "stm32h7xx_hal_sdram.h"
#endif /* HAL_SDRAM_MODULE_ENABLED */

#ifdef HAL_SPI_MODULE_ENABLED
 #include "stm32h7xx_hal_spi.h"
#endif /* HAL_SPI_MODULE_ENABLED */

#ifdef HAL_SPDIFRX_MODULE_ENABLED
 #include "stm32h7xx_hal_spdifrx.h"
#endif /* HAL_SPDIFRX_MODULE_ENABLED */

#ifdef HAL_SWPMI_MODULE_ENABLED
 #include "stm32h7xx_hal_swpmi.h"
#endif /* HAL_SWPMI_MODULE_ENABLED */

#ifdef HAL_TIM_MODULE_ENABLED
 #include "stm32h7xx_hal_tim.h"
#endif /* HAL_TIM_MODULE_ENABLED */

#ifdef HAL_UART_MODULE_ENABLED
 #include "stm32h7xx_hal_uart.h"
#endif /* HAL_UART_MODULE_ENABLED */

#ifdef HAL_USART_MODULE_ENABLED
 #include "stm32h7xx_hal_usart.h"
#endif /* HAL_USART_MODULE_ENABLED */

#ifdef HAL_IRDA_MODULE_ENABLED
 #include "stm32h7xx_hal_irda.h"
#endif /* HAL_IRDA_MODULE_ENABLED */

#ifdef HAL_SMARTCARD_MODULE_ENABLED
 #include "stm32h7xx_hal_smartcard.h"
#endif /* HAL_SMARTCARD_MODULE_ENABLED */

#ifdef HAL_SMBUS_MODULE_ENABLED
 #include "stm32h7xx_hal_smbus.h"
#endif /* HAL_SMBUS_MODULE_ENABLED */

#ifdef HAL_WWDG_MODULE_ENABLED
 #include "stm32h7xx_hal_wwdg.h"
#endif /* HAL_WWDG_MODULE_ENABLED */

#ifdef HAL_PCD_MODULE_ENABLED
 #include "stm32h7xx_hal_pcd.h"
#endif /* HAL_PCD_MODULE_ENABLED */

#ifdef HAL_HCD_MODULE_ENABLED
 #include "stm32h7xx_hal_hcd.h"
#endif /* HAL_HCD_MODULE_ENABLED */

/* ZH: 导出宏。 EN: Exported macro ------------------------------------------------------------ */
#ifdef  USE_FULL_ASSERT
/* ZH: assert_param 宏用于函数参数检查。expr 为假时调用 assert_failed，报告失败调用的源文件名和行号；为真无返回值。@retval 无。 EN: * @brief The assert_param macro is used for function's parameters check. * @param expr: If expr is false, it calls assert_failed function * which reports the name of the source file and the source * line number of the call that failed. * If expr is true, it returns no value. * @retval None */
  #define assert_param(expr) ((expr) ? (void)0U : assert_failed((uint8_t *)__FILE__, __LINE__))
/* ZH: 导出函数。 EN: Exported functions ------------------------------------------------------- */
  void assert_failed(uint8_t *file, uint32_t line);
#else
  #define assert_param(expr) ((void)0U)
#endif /* USE_FULL_ASSERT */

#ifdef __cplusplus
}
#endif

#endif /* STM32H7xx_HAL_CONF_H */


