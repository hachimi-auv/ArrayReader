# L1 V1-mini 1.1.0 双目标候选 · 维护者烧录与恢复说明 / Maintainer flashing and recovery guide

**状态：离线验证候选；未实板、未烧录、非生产签名、未启用在线更新。** 本说明只供有权限的维护者在受控台架上使用；普通用户和应用内更新路径不使用本文件。

## 0. 先读 / Read first

- 本固件为 **L1 V1-mini / layout01**（2026-12-31 的 1.0.2 接线）准备，应用版本 **1.1.0**、协议 **1.1**。支持两个目标：**H750VB = STM32H750VBT6，128 KiB**；**H743VI = STM32H743VIT6，2048 KiB**。必须按板上实际 MCU 选择对应文件。
- 旧 `fw-L1-V1-mini-v1.0.1` Release 面向旧布线，**不能**烧到 layout01 硬件；旧 Release 保持原样。
- 本候选未实板验收：身份、烧录、回读、真实采集/精度/时序/断电恢复与回滚均未验证；`hardware_writes=false`。不得把本候选当作正式生产发布或自动更新源。
- 桌面端和网页端仍不提供固件写入/安装入口；必须通过板卡专用 SWD 流程，不允许通过应用内更新、串口裸写或 `BOOT0` 系统 ROM 刷写。
- 本 Release 的 BIN/HEX 是**原始 ARM 镜像，不是生产签名的更新包**；本 Release 不发布 `catalog-v2.json`、生产信任或自动更新目录。

## 1. 确认目标与硬件 / Identify target and board

1. 确认板型 L1 / V1-mini、硬件布局 **layout01**；检查 PCB 丝印/硬件说明，确认实际焊接 MCU 是 STM32H750VBT6 还是 STM32H743VIT6。
2. 文件选择：
   - H750VB（128 KiB）：`ArrayReader-fw-L1-V1-mini-H750VB-layout01-1.1.0-normal.bin/.hex`
   - H743VI（2048 KiB）：`ArrayReader-fw-L1-V1-mini-H743VI-layout01-1.1.0-normal.bin/.hex`
3. 不要按文件名、USB 口名、板卡历史记录或容量猜测 MCU 型号；以实际 MCU 丝印与硬件设计为准。若不能确认，停止烧录。
4. SWD 接口为 **CN2 自定义 2×5、1.27 mm 排针，不是标准 Cortex 10 针接口**。硬件指南给出的连接：pin 1 经 100 Ω 接 NRST，pin 2 经 100 Ω 接 SWCLK，pin 4 经 100 Ω 接 SWDIO，pin 5/6 接 GND；pin 7/8 并接后经 10 MΩ 下拉；pin 3/9/10 未连接。不要直接插标准调试排线，逐针核对后再接。

## 2. 烧录前检查 / Before programming

- 断开阵列激励前端/负载（FPC 排线按维护规程处理）；确认 3V3A/3V3D 电源正常，SWD 适配器电平与目标板匹配（3.3 V），共地。
- 核对 `FW-SHA256SUMS.txt` 中对应 BIN/HEX 的 SHA-256、字节数和 `manifest-*.json`；任何不一致都停止。
- 记录当前固件与板卡身份；准备恢复手段（同型号旧镜像/已批准构建）。

## 3. 仅限维护者的 SWD 烧录 / Maintainer-only SWD programming（本次未执行）

1. 使用 ST-LINK 或等效、已核验的 SWD 编程器；只连接 SWDIO/SWCLK/NRST/GND/3V3，不接 BOOT0。
2. 按维护者实际工具链，写对应目标的 `*.hex`，或将 `*.bin` 写到 `0x08000000`（H750 为单 128 KiB 扇区；H743 为双 bank，但本候选只使用起始应用镜像，不声明 OTA/双分区回滚）。示例（仅在维护者确认工具/目标后使用）：`STM32_Programmer_CLI -c port=SWD -w <file>.hex -v -rst`。
3. 不修改选项字节、读保护或量产配置；不擦除无关区域；不把“整片擦除”当作常规步骤。
4. 编程后复位，核对写入摘要/读回（工具支持时）；若校验失败、目标不匹配或出现异常，停止并恢复已知镜像。
5. 复位后由维护者用只读方式读取 `GET_INFO`：期望 app `1.1.0`、protocol `1.1`、硬件 `V1-mini`、layout01；并与 BIN SHA-256 对应。若应用/目标/布局不符，立即停止。
6. 实板未验收；烧录后仍需按下述“待测”完成验证，任何异常不应投入正式使用。

## 4. 恢复 / Recovery

- 本候选不声明自动回滚、双分区或 OTA。恢复由维护者使用同型号的已知镜像按同一 SWD 流程重写。
- 固件不提供用户可写校准区；不修改选项字节/读保护。断电、IWDG 或异常后重新上电先从安全空闲开始；实际断电恢复未验证。

## 5. 待实板验证 / Pending hardware validation

- 身份/INFO 逐镜像回读、烧录/回读、USB/UART 真实采集、时序/吞吐/长稳、ADC 噪声/偏置/温漂/串扰、5M/10M/30M/50M/开路/100 Ω 实物、F/U 实验档、断电/复位与回滚均未执行。
- 详细离线证据与限制见项目内 B 返修 02 交付、C 复验与主验收记录；本 Release 页面只汇总候选与验证边界。
