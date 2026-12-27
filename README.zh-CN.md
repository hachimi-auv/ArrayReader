# ArrayReader — 面向 Windows 的无源电阻传感器阵列读出工具

[English](README.md) · 简体中文

**ArrayReader** 用于读取无源电阻传感器阵列，并在 Windows 上实时显示为电阻热图。板卡输出电阻（R16）；当提供与传感器匹配的标定曲线时，上位机可由电阻估算压力。项目以 **L1 V1-mini 12 × 12** 读出板为目标，也提供用于开发的离线 SIM 配置。

![ArrayReader 主窗口：12 × 12 电阻热图、选中点读数和状态栏（模拟数据）](docs/images/arrayreader-main-zh-CN.png)

## 下载

当前发布为 **ArrayReader 1.2.1**（Windows x64，2026-12-27）。旧 1.2.0 发布保持原样。见[全部发布](https://github.com/hachimi-auv/ArrayReader/releases)或[最新发布](https://github.com/hachimi-auv/ArrayReader/releases/latest)。

| 下载 | 说明 | 字节数 |
|---|---|---:|
| [ArrayReader-1.2.1-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64-setup.exe) | Windows x64 安装包（简体中文 / English 向导）；多数用户建议选这个 | 51,880,018 |
| [ArrayReader-1.2.1-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64.zip) | Windows x64 便携包。请完整解压，保持 `_internal` 与 `ArrayReader.exe` 同级 | 75,351,475 |
| [SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/SHA256SUMS.txt) | 安装器、ZIP、包内 EXE 及附带的中英文发布说明、运行说明的校验值 | 735 |
| [fw-L1-V1-mini-v1.0.1 发布](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini 固件 1.0.1 候选：`firmware.bin`（56,128 字节）与 `firmware.hex`（157,963 字节） | — |

同页还附中英文发布说明与运行说明，附件名为 `RELEASE_NOTES.*.md` 与 `RUNNING_GUIDE.*.md`（ASCII 名称）。

主要下载的 SHA-256：

- 安装器：`5e2539c616eca5f9d8c699c42079a51a08ba2e538bb0064e804b78deca87d27d`
- 便携 ZIP：`bcb1ac0c7d3f8b65f159ecd4293bd11336771ea450a089a6b6d98e1f9f0f0832`
- 包内 `ArrayReader.exe`：`9dd75adb21b65b5b9679da26ac1764c6d862d22a68994864194a9e3e0ef0b8b6`

这些包没有代码签名，Windows 可能显示 SmartScreen 提示，请先核对 SHA-256 再运行。安装器已编译，但未在干净机器上实际安装、升级或卸载。若不想用安装器，可用便携包。

## 1.2.1 的修复

- 仿真压力改为按 START 后的真实经过时间推进，不再按帧序号，因此 500 Hz 与 10 Hz 在同一绝对时刻的采样相位及电阻/压力一致。保留 500 Hz 参考步进（2 ms = 0.035）后，10 Hz 相邻帧变化更大（本机检查中，相邻帧平均电阻差约为 500 Hz 相邻帧的 31.81 倍）。
- 左侧栏 11 个按钮全部登记图标名并按主题文字色重绘，深色主题用浅色图标、浅色主题用深色图标，六主题下保持一致。
- 统一 Segoe UI / Microsoft YaHei UI 13 px 字体、28 px 顶栏操作按钮与 24 px 下拉框/输入框/数字框（离屏实测）；输入框边框由主题颜色派生，悬停/聚焦使用强调色；禁用态改为中性实线边框，并移除树控件的蓝色焦点外框。
- 安装器不再继承上次的附加任务选择（`UsePreviousTasks=no`），桌面快捷方式任务保持默认不勾选。协议 1.0、记录格式、固件更新状态机与组件/软件更新逻辑不变；没有新固件。

## 能用来做什么

- 通过 L1 V1-mini 读出板读取 **12 × 12 无源电阻传感器阵列**（12 根行线、12 根列线），显示热图、选中点读数和时序曲线。
- 记录、回放并导出数据（原始帧、索引、温度事件、矩阵与选点 CSV）。
- 导入传感器标定曲线；只有曲线与传感器匹配时才把电阻换算为压力，未标定点会明确显示。
- MCU 芯片温度与传感器温度分开显示（L1 V1-mini 只有 MCU 结温，传感器温度未配备）。
- **软件更新中心**：支持本地文件或 HTTPS 的签名目录，区分 Stable（默认）与自愿开启的 Beta，按语义版本、平台和协议筛选；由用户显式下载，不自动安装。生产更新源和生产信任未配置；默认不联网。
- **扩展中心**：内置 L1 V1-mini 与 SIM 支持资源，断网首启可用；可从离线 `.arboard` 或签名目录导入并校验板卡支持包（签名、摘要、兼容性），支持更新、回退、禁用与恢复内置。采集中锁定当前版本；暂存版本只有用户显式确认才会启用。
- 固件中心：签名目录流程、下载校验和模拟更新器；不会对 L1 做真实固件写入。
- 同一窗口、同一程序：简体中文与 English 运行时切换；六套主题；命令面板与离线帮助；SMIL 标识素材和固定多尺寸应用图标。
- 离线 SIM 配置（24 × 40、32 × 32、100 × 100 以及小型测试夹具）让没有板卡时也能体验界面。

## 快速开始

1. 从上面下载安装器或便携 ZIP。便携 ZIP 请完整解压出 `ArrayReader-1.2.1-win-x64` 文件夹，不要只取出裸 EXE。
2. 运行 `ArrayReader.exe`。首次启动在欢迎页选择简体中文或 English；之后可在“设置 → 语言”或 Ctrl+Shift+P → “语言 / Language”切换。
3. 没有硬件时，可用演示 / 模拟配置：程序能显示生成的矩阵，并可离线记录、回放。
4. 使用 L1 V1-mini 板时，先读 [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）。选择固件前核对板型标识和硬件修订版。
5. 需要从源码运行？使用 Windows x64、CPython 3.13.15 与 `01_通用上位机/源码/requirements.lock.txt`，然后执行 `python -B 01_通用上位机/源码/main.py`。详见[源码说明](01_通用上位机/源码/README.md)。

## 当前硬件与兼容性

L1 V1-mini 为 12 × 12 读出板：12 根行线、12 根列线、24 个端口，仅正向行发列收，读出方案为 `ctia_adc`。本树固件为 1.0.1（`build_id dual01-1.0.1`，协议 1.1）。SIM 板（model 0xFF01）是虚拟板，只用于模拟和回放。其他板型或修订版默认未登记，不能控制。经签名的外部板卡支持包是扩展输入，不等于新增正式支持的硬件；必须匹配设备报告的板型身份、协议、映射、固件范围和上位机范围，且不会开启真实硬件写入。

表格、规则和事实来源见[板卡兼容表](docs/board-compatibility.zh-CN.md)。

## 已验证与未验证

1.2.1 本地源码级离线测试已验证：

- 反馈修复01 回归 **3/3**（仿真时间速率、六主题左栏图标与控件尺寸、安装器任务默认）；C 契约样本 **65/65**（软件 29、组件 22、更新服务 12、固件 2），另有 6 项有效缓存、旧序号保留、仿真真实时间速率、版本 1.2.1、带版 Beta 文件名与内置清单抽查；更新扩展源码专项：软件 16/16、组件 7/7、集成 4/4、02 核心 5/5、02 界面 12/12、03 返修 8/8、04 返修 4/4。
- 保留回归：双语核心 13/13、状态 6/6、返修 23/23、校验 16/16、路径 13/13、主题 12/12、绑定 6/6、标识 21/21；1239 对词条与 10 对帮助页；260 个文档字符串与 560 个注释块；安装器静态检查 19 项；中英自检各 10/10。
- 双板模拟连续录盘 60 秒（500 Hz + 10 Hz），12 轮更新、主题与语言操作：30171 + 603 帧，零缺口、零坏 CRC；离屏几何矩阵 288 个组合全部通过（6 主题 × 2 语言 × 3 尺寸 × 4 缩放因子 × 2 个测试文件）。
- 1.2.1 包：重新解压的 `ArrayReader.exe` 报告 `ArrayReader 1.2.1 (2026-12-27) protocol 1.0`，大小 6,659,882 字节（SHA-256 `9dd75adb21b65b5b9679da26ac1764c6d862d22a68994864194a9e3e0ef0b8b6`）；中英自检各 10/10；ZIP 337 个条目 CRC 全通过且均以 `ArrayReader-1.2.1-win-x64/` 开头；安装器 ProductVersion 为 1.2.1，未签名。
- 固件 1.0.1：核心 328 项、扫描 76 项通过；67 帧轨迹（30 条主机请求、37 条应答、37 个用例）；双语注释改动前后 BIN/HEX 相同。构建成功不等于实板验证。

未验证：真实 L1 板卡、USB/UART 传输、物理热插拔、测量精度或长期稳定性；实际运行安装器、升级、卸载和 SmartScreen 行为；在真实安装向导中目视核对“选择附加任务”页；真实显示器上的混合 DPI；macOS/Linux/arm64；真实 HTTPS 目录/证书/重定向、生产更新源或生产签名；实板组件更新；已安装副本经线上目录升级到 1.2.1。已知未关闭问题：H03、H04（上位机），F06、F07（固件）。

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
| `01_通用上位机/源码/` | Windows 上位机源码（Python 3.13 / PySide6 6.12）：协议、采集、记录、标定、软件更新/扩展中心、固件中心、测试与安装器源码 |
| `01_通用上位机/主题/` | 六套主题 JSON 文件 |
| `03_板卡/L1/V1-mini/固件/` | L1 V1-mini 固件 1.0.1 候选源码、测试及双语文档 |
| `09_发布/板端/L1/V1-mini/1.0.1/` | 已跟踪的候选 `firmware.bin` 与 `firmware.hex` |
| `10_用户手册/` | 中文帮助页、`en-US/` 英文页以及 `帮助索引.json` |
| `SCH/`、`PCB/` | 空占位目录（`.gitkeep`）；不包含硬件设计文件 |

## 关键词 / Keywords

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## 访问与许可

本仓库为公开仓库：任何人都可以查看源码并下载发布物。项目尚未选定开源许可证。见 [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) 与 [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt)；第三方组件仍适用其各自许可证。
