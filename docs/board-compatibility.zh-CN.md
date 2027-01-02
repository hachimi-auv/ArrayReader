# 板卡兼容表

[English](board-compatibility.md) · 简体中文

ArrayReader 1.3.4（2027-01-01）的状态。以下均为源码与配置事实，不是实板验收结论。

| 板型标识 | 硬件修订版 | model | 几何 | 方向 | 读出方案 | 本树中的固件 | 状态 |
|---|---|---|---|---|---|---|---|
| L1 | V1-mini | 1 | 12 × 12 | 仅 FWD | ctia_adc | 已跟踪的 1.0.1 候选（`dual01-1.0.1`，旧布线；与已公开的 V1-mini 硬件设计文件不兼容）；1.1.0 双目标候选预发布（H750VB/H743VI，layout01） | 设计阶段；离线源码/候选验证通过；实板未验证 |
| SIM | virtual | 0xFF01 | SIM-24：24 × 40；SIM-32：32 × 32 | FWD / REV | SIM-24：ctia_adc；SIM-32：ctia_time | 无 | 仅离线模拟 |
| SIM | large | 0xFF01 | SIM-100：100 × 100 | FWD / REV | ctia_adc | 无 | 仅离线模拟 |
| 其他 | — | — | — | — | — | 无 | 未登记：只读，不能控制 |

## 规则

- L1 V1-mini 为 12 × 12 读出板，12 根行线、12 根列线、24 个端口；只登记 `ctia_adc`，只支持正向（FWD）行发列收。使用配置组合 `L1-12`（`05_配置组合/L1-12.json`）。板卡定义见 `03_板卡/L1/V1-mini/board.json`；`03_板卡/L1/V1-mini/固件/version.json` 记录固件 1.0.1、硬件修订 V1-mini、协议 major 1 / minor 1、build_id `dual01-1.0.1`。
- [已公开的 L1 V1-mini 硬件设计文件](../hardware/L1/V1-mini/README.zh-CN.md)为设计验证版布线。已跟踪的 1.0.1 固件候选对应旧布线，与本布线**不兼容**；尚无固件针对公开布线完成实板验证。1.1.0 双目标候选是面向 layout01 的离线验证、未实板预发布（H750VB/H743VI）；它不是自动更新源，也不开放应用内写入。当前引脚映射、注意事项与 Release `FLASH_GUIDE` 见[硬件说明](../hardware/L1/V1-mini/README.zh-CN.md)。
- L1 V1-mini 固件 `hardware_writes=false`，未声明更新能力。它只报告 MCU 结温源，传感器温度未配备。L1 不得使用反扫方向。
- SIM 是仅用于模拟和回放的草案虚拟板（model 0xFF01）。SIM-24 使用 `03_板卡/SIM/virtual.json`（64 口）与 `ctia_adc`；SIM-32 使用同一块板与 `ctia_time`；SIM-100 使用 `03_板卡/SIM/large.json`（200 口）与 `ctia_adc`。不要把只有 SIM 支持的双向命令发给真实串口。
- 其他板型或修订版默认未登记：程序按只读处理，不允许控制。经签名和兼容检查的外部 `.arboard` 支持包可扩展支持，但不等于新增正式随应用提供的板型或实板验证；未知、歧义、不匹配或不兼容的板仍只读，且外部包不得声明真实硬件写入。
- 板卡定义均为 `hardware_writes=false`；本轮不测试硬件，也不修改任何板卡定义。

## 依据

- L1：[`board.json`](../03_板卡/L1/V1-mini/board.json)、[`L1-12.json`](../05_配置组合/L1-12.json)、[`version.json`](../03_板卡/L1/V1-mini/固件/version.json)、[已公开的硬件设计文件](../hardware/L1/V1-mini/README.zh-CN.md)
- SIM：[`virtual.json`](../03_板卡/SIM/virtual.json)、[`large.json`](../03_板卡/SIM/large.json)、[`SIM-24.json`](../05_配置组合/SIM-24.json)、[`SIM-32.json`](../05_配置组合/SIM-32.json)、[`SIM-100.json`](../05_配置组合/SIM-100.json)
- 读出方案：[`ctia_adc.json`](../04_读出方案/ctia_adc.json)、[`ctia_time.json`](../04_读出方案/ctia_time.json)
