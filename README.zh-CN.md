# ArrayReader — 面向 Windows 的无源电阻传感器阵列读出工具

[English](README.md) · 简体中文

**ArrayReader** 用于读取无源电阻传感器阵列，并在 Windows 上实时显示为电阻热图。板卡输出电阻（R16）；当提供与传感器匹配的标定曲线时，上位机可由电阻估算压力。项目以 **L1 V1-mini 12 × 12** 读出板为目标，也提供用于开发的离线 SIM 配置。

![ArrayReader 主窗口：12 × 12 电阻热图、选中点读数和状态栏（模拟数据）](docs/images/arrayreader-main-zh-CN.png)

## 下载

当前发布为 **ArrayReader 1.1.0**（Windows x64，2026-12-27）。见[全部发布](https://github.com/hachimi-auv/ArrayReader/releases)或[最新发布](https://github.com/hachimi-auv/ArrayReader/releases/latest)。

| 下载 | 说明 | 字节数 |
|---|---|---:|
| [ArrayReader-1.1.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/ArrayReader-1.1.0-win-x64-setup.exe) | Windows x64 安装包（简体中文 / English 向导）；多数用户建议选这个 | 51,184,927 |
| [ArrayReader-1.1.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/ArrayReader-1.1.0-win-x64.zip) | Windows x64 便携包。请完整解压，保持 `_internal` 与 `ArrayReader.exe` 同级 | 74,628,678 |
| [SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/SHA256SUMS.txt) | 安装器、ZIP、EXE 及附带的发布说明、运行说明的校验值 | 735 |
| [fw-L1-V1-mini-v1.0.1 发布](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini 固件 1.0.1 候选：`firmware.bin`（56,128 字节）与 `firmware.hex`（157,963 字节） | — |

同页还附中英文发布说明与运行说明，附件名为 `RELEASE_NOTES.*.md` 与 `RUNNING_GUIDE.*.md`（ASCII 名称）。

主要下载的 SHA-256：

- 安装器：`8c7ddeca5439cf3531b42d57fa5c4a3b75af9468436b4d44ae3b561c59cb22ca`
- 便携 ZIP：`e576bfcec35aff56c3c1f2e38accd55552fb2fcd9f406c609528ec0450b38b8a`
- 包内 `ArrayReader.exe`：`d17c0a591aa14a7a929204bd44aa3ff5db502b50da99ba9bf58a9858b1bceced`

这些包没有代码签名，Windows 可能显示 SmartScreen 提示，请先核对 SHA-256 再运行。本轮安装器已编译，但未在干净机器上实际安装。若不想用安装器，可用便携包。

## 能用来做什么

- 通过 L1 V1-mini 读出板读取 **12 × 12 无源电阻传感器阵列**（12 根行线、12 根列线），显示热图、选中点读数和时序曲线。
- 记录、回放并导出数据（原始帧、索引、温度事件、矩阵与选点 CSV）。
- 导入传感器标定曲线；只有曲线与传感器匹配时才把电阻换算为压力，未标定点会明确显示。
- MCU 芯片温度与传感器温度分开显示（L1 V1-mini 只有 MCU 结温，传感器温度未配备）。
- 固件中心：签名目录流程、下载校验和模拟更新器；不会对 L1 做真实固件写入。
- 同一窗口、同一程序：简体中文与 English 运行时切换；六套主题；命令面板与离线帮助。
- 离线 SIM 配置（24 × 40、32 × 32、100 × 100 以及小型测试夹具）让没有板卡时也能体验界面。

## 快速开始

1. 从上面下载安装器或便携 ZIP。便携 ZIP 请完整解压出 `ArrayReader-1.1.0-win-x64` 文件夹，不要只取出裸 EXE。
2. 运行 `ArrayReader.exe`。首次启动在欢迎页选择简体中文或 English；之后可在“设置 → 语言”或 Ctrl+Shift+P → “语言 / Language”切换。
3. 没有硬件时，可用演示 / 模拟配置：程序能显示生成的矩阵，并可离线记录、回放。
4. 使用 L1 V1-mini 板时，先读 [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）。选择固件前核对板型标识和硬件修订版。
5. 需要从源码运行？使用 Windows x64、CPython 3.13.15 与 `01_通用上位机/源码/requirements.lock.txt`，然后执行 `python -B 01_通用上位机/源码/main.py`。详见[源码说明](01_通用上位机/源码/README.md)。

## 当前硬件与兼容性

L1 V1-mini 为 12 × 12 读出板：12 根行线、12 根列线、24 个端口，仅正向行发列收，读出方案为 `ctia_adc`。本树固件为 1.0.1（`build_id dual01-1.0.1`，协议 1.1）。SIM 板（model 0xFF01）是虚拟板，只用于模拟和回放。其他板型或修订版未登记，不能控制。

表格、规则和事实来源见[板卡兼容表](docs/board-compatibility.zh-CN.md)。

## 已验证与未验证

源码级离线测试已验证：

- 最新独立上位机源码验收 47/47 专项通过，并有既有回归通过；双板模拟持续 60.001 秒、切换语言 20 次（30026 + 600 帧，零缺帧、重复、过期帧或 CRC 错误）；1039 对词条、10 对帮助页；自有源码的注释/文档字符串成对。
- 1.1.0 包：重新解压的 `ArrayReader.exe` 报告 `ArrayReader 1.1.0 (2026-12-27) protocol 1.0`；自检 zh-CN 10/10、en-US 10/10 通过；ZIP 有 328 个条目，CRC 全通过，条目与 stage 文件集一致。
- 固件 1.0.1：核心 328 项、扫描 76 项通过；67 帧轨迹（30 条主机请求、37 条应答、37 个用例）；双语注释改动前后 BIN/HEX 相同。构建成功不等于实板验证。

未验证：真实 L1 板卡、USB/UART 传输、物理热插拔、测量精度或长期稳定性；实际运行安装器、升级、卸载和 SmartScreen 行为；真实显示器上的混合 DPI；macOS。已知未关闭问题：H03、H04（上位机），F06、F07（固件）。

**固件注意：** 1.0.1 是离线验证候选。板端写入路径关闭（`hardware_writes=false`，未声明更新能力）。不要对工作中的板卡强刷裸 BIN/HEX 或改动 BOOT 选项；维护者必须按本板专用 SWD 流程操作。使用前请读[固件 README](03_板卡/L1/V1-mini/固件/README.md)（[English](03_板卡/L1/V1-mini/固件/README.en.md)）。

## 文档

- [软件使用说明](10_用户手册/01_软件使用说明.md)（[English](10_用户手册/en-US/software.md)）
- [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）
- [安装、更新与恢复说明](docs/install-update.zh-CN.md)
- [板卡兼容表](docs/board-compatibility.zh-CN.md)
- [固件 README](03_板卡/L1/V1-mini/固件/README.md)（[English](03_板卡/L1/V1-mini/固件/README.en.md)）
- [更新日志](CHANGELOG.zh-CN.md) · [分享说明](docs/share.zh-CN.md)

## 仓库结构

| 路径 | 内容 |
|---|---|
| `01_通用上位机/源码/` | Windows 上位机源码（Python 3.13 / PySide6 6.12）：协议、采集、记录、标定、固件中心、测试与安装器源码 |
| `01_通用上位机/主题/` | 六套主题 JSON 文件 |
| `03_板卡/L1/V1-mini/固件/` | L1 V1-mini 固件 1.0.1 候选源码、测试及双语文档 |
| `09_发布/板端/L1/V1-mini/1.0.1/` | 已跟踪的候选 `firmware.bin` 与 `firmware.hex` |
| `10_用户手册/` | 中文帮助页、`en-US/` 英文页以及 `帮助索引.json` |
| `SCH/`、`PCB/` | 空占位目录（`.gitkeep`）；不包含硬件设计文件 |

## 关键词 / Keywords

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## 访问与许可

本仓库为公开仓库：任何人都可以查看源码并下载发布物。项目尚未选定开源许可证。见 [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) 与 [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt)；第三方组件仍适用其各自许可证。
