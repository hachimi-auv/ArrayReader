# ArrayReader — 面向 Windows 的无源电阻传感器阵列读出工具

[English](README.md) · 简体中文

**ArrayReader** 用于读取无源电阻传感器阵列，并在 Windows 上实时显示为电阻热图。板卡输出电阻（R16）；当提供与传感器匹配的标定曲线时，上位机可由电阻估算压力。项目以 **L1 V1-mini 12 × 12** 读出板为目标，也提供用于开发的离线 SIM 配置。

![ArrayReader 主窗口：12 × 12 电阻热图、选中点读数和状态栏（模拟数据）](docs/images/arrayreader-main-zh-CN.png)

## 下载

当前发布为 **ArrayReader 1.2.2**（Windows x64，2026-12-28）。旧 1.2.1 发布保持原样。见[全部发布](https://github.com/hachimi-auv/ArrayReader/releases)或[最新发布](https://github.com/hachimi-auv/ArrayReader/releases/latest)。

| 下载 | 说明 | 字节数 |
|---|---|---:|
| [ArrayReader-1.2.2-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/ArrayReader-1.2.2-win-x64-setup.exe) | Windows x64 安装包（简体中文 / English 向导）；多数用户建议选这个 | 51,923,872 |
| [ArrayReader-1.2.2-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/ArrayReader-1.2.2-win-x64.zip) | Windows x64 便携包。请完整解压，保持 `_internal` 与 `ArrayReader.exe` 同级 | 75,390,469 |
| [fw-L1-V1-mini-v1.0.1 发布](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini 固件 1.0.1 候选：`firmware.bin`（56,128 字节）与 `firmware.hex`（157,963 字节） | — |

本页附安装器与便携 ZIP，变更摘要见下。已签名的 Stable 软件更新清单发布在 `distribution/software/stable.json`（序号 1，有效期至 2027-06-26，由 `arrayreader-software-prod-2026` 签名，指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）。

主要下载的 SHA-256：

- 安装器：`3474b809abf95ed1c06a58eac6b84bc12baa2d7bef66c78505f31cc68176e7c7`
- 便携 ZIP：`33aaa14495886b6bc4b532a9a3bf5cb3a3f441b935736da835f46bf43e7e64d7`
- 包内 `ArrayReader.exe`：`50b6188596a50a4ad318973d75e8790eb3e24b9766e1f6fc53a94b3086cbdee9`

这些包没有代码签名，Windows 可能显示 SmartScreen 提示，请先核对 SHA-256 再运行。安装器已编译，但未在干净机器上实际安装、升级或卸载。若不想用安装器，可用便携包。

## 1.2.2 的变更

- **软件更新入口**：底栏最左侧常驻可点击的更新状态、Ctrl+Shift+P 命令、设置/主题对话框底部的按钮打开同一个软件更新对话框。联网授权默认关闭，与固件/组件授权独立；打开对话框、仅勾选或切换通道都不发请求。
- **官方签名与更新源**：Stable 预配置为官方 Raw 地址 `https://raw.githubusercontent.com/hachimi-auv/ArrayReader/main/distribution/software/stable.json`；Beta 保持未开通，且不会回退到 Stable。软件专用生产公钥 `arrayreader-software-prod-2026`（指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）独立于固件/组件信任内置。已签名的 Stable 清单（序号 1，有效期至 2027-06-26）登记 1.2.2 安装器与便携 ZIP。
- **安装形态与下载**：安装版选择 `setup.exe`，便携版选择 `.zip`；核对目录、摘要、大小与签名后再下载，由用户手动安装，不自动执行安装器。来源/通道/目标/授权变化会清除旧下载状态但保留已下载文件；过期的高序号不覆盖最后可用缓存。
- **预检、阅读与维护者工具**：预检核对候选自带信任/来源与精确资产/URL，并分别核对声明目标客户端（默认 Windows x64、协议 1.0、Windows 10.0.22631，可显式覆盖）能否收到指定安装版/便携版。长更新说明阅读保持滚动位置、选区与焦点；菜单 4 接受 `y/yes/是` 与 `n/no/否`，无法识别时重新询问。
- **迁移说明**：1.2.0 与 1.2.1 不含常驻软件更新入口、生产软件公钥或官方源。请手动更新一次到 1.2.2，再在“软件更新”页启用联网检查。首份清单登记 1.2.2，所以首次成功检查会显示当前 1.2.2 已是最新；要看到新版提示需要下一次真实更高版本发布。

## 能用来做什么

- 通过 L1 V1-mini 读出板读取 **12 × 12 无源电阻传感器阵列**（12 根行线、12 根列线），显示热图、选中点读数和时序曲线。
- 记录、回放并导出数据（原始帧、索引、温度事件、矩阵与选点 CSV）。
- 导入传感器标定曲线；只有曲线与传感器匹配时才把电阻换算为压力，未标定点会明确显示。
- MCU 芯片温度与传感器温度分开显示（L1 V1-mini 只有 MCU 结温，传感器温度未配备）。
- **软件更新中心**：支持本地文件或 HTTPS 的签名目录以及官方 Stable 源；Stable（默认）与自愿开启的 Beta；按语义版本、平台和协议筛选；由用户显式下载，不自动安装。已配置软件生产公钥与已签名的 Stable 清单；默认不联网，仅显式授权后才请求；Beta 未开通。
- **扩展中心**：内置 L1 V1-mini 与 SIM 支持资源，断网首启可用；可从离线 `.arboard` 或签名目录导入并校验板卡支持包（签名、摘要、兼容性），支持更新、回退、禁用与恢复内置。采集中锁定当前版本；暂存版本只有用户显式确认才会启用。
- 固件中心：签名目录流程、下载校验和模拟更新器；不会对 L1 做真实固件写入。
- 同一窗口、同一程序：简体中文与 English 运行时切换；六套主题；命令面板与离线帮助；SMIL 标识素材和固定多尺寸应用图标。
- 离线 SIM 配置（24 × 40、32 × 32、100 × 100 以及小型测试夹具）让没有板卡时也能体验界面。

## 快速开始

1. 从上面下载安装器或便携 ZIP。便携 ZIP 请完整解压出 `ArrayReader-1.2.2-win-x64` 文件夹，不要只取出裸 EXE。
2. 运行 `ArrayReader.exe`。首次启动在欢迎页选择简体中文或 English；之后可在“设置 → 语言”或 Ctrl+Shift+P → “语言 / Language”切换。
3. 没有硬件时，可用演示 / 模拟配置：程序能显示生成的矩阵，并可离线记录、回放。
4. 使用 L1 V1-mini 板时，先读 [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）。选择固件前核对板型标识和硬件修订版。
5. 需要从源码运行？使用 Windows x64、CPython 3.13.15 与 `01_通用上位机/源码/requirements.lock.txt`，然后执行 `python -B 01_通用上位机/源码/main.py`。详见[源码说明](01_通用上位机/源码/README.md)。

## 当前硬件与兼容性

L1 V1-mini 为 12 × 12 读出板：12 根行线、12 根列线、24 个端口，仅正向行发列收，读出方案为 `ctia_adc`。本树固件为 1.0.1（`build_id dual01-1.0.1`，协议 1.1）。SIM 板（model 0xFF01）是虚拟板，只用于模拟和回放。其他板型或修订版默认未登记，不能控制。经签名的外部板卡支持包是扩展输入，不等于新增正式支持的硬件；必须匹配设备报告的板型身份、协议、映射、固件范围和上位机范围，且不会开启真实硬件写入。

表格、规则和事实来源见[板卡兼容表](docs/board-compatibility.zh-CN.md)。

## 已验证与未验证

1.2.2 本地源码级离线测试已验证：

- 软件更新入口 01/02/03 回归：核心 6/6、3/3、1/1；界面 5/5、5/5、1/1；工具 3/3、3/3、1/1。C 共享契约样本 65/65（软件 29、组件 22、更新服务 12、固件 2），另有 2 项额外检查；更新扩展源码专项：软件 16/16、组件 7/7、集成 4/4、02 核心 5/5、02 界面 12/12、03 返修 8/8、04 返修 4/4。
- 保留回归：双语核心 13/13、状态 6/6、返修 23/23、校验 16/16、路径 13/13、主题 12/12、绑定 6/6、标识 21/21、反馈 3/3；1280 对词条与 10 对帮助页；405 个文档字符串与 640 个注释块；安装器静态检查 20 项；中英自检各 10/10。
- 双板模拟连续录盘 60 秒（500 Hz + 10 Hz），12 轮更新、主题与语言操作：30135 + 602 帧，零缺口、零坏 CRC；离屏几何矩阵 288 个组合全部通过。
- 1.2.2 包：重新解压的 `ArrayReader.exe` 报告 `ArrayReader 1.2.2 (2026-12-28) protocol 1.0`，大小 6,681,531 字节（SHA-256 `50b6188596a50a4ad318973d75e8790eb3e24b9766e1f6fc53a94b3086cbdee9`）；中英自检各 10/10；ZIP 339 个条目 CRC 全通过且均以 `ArrayReader-1.2.2-win-x64/` 开头；安装器 ProductVersion 为 1.2.2，未签名。
- 固件 1.0.1：核心 328 项、扫描 76 项通过；67 帧轨迹（30 条主机请求、37 条应答、37 个用例）；双语注释改动前后 BIN/HEX 相同。构建成功不等于实板验证。

未验证：真实 L1 板卡、USB/UART 传输、物理热插拔、测量精度或长期稳定性；实际运行安装器、升级、卸载和 SmartScreen 行为；在真实安装向导中目视核对“选择附加任务”页；真实显示器上的混合 DPI；macOS/Linux/arm64；真实 HTTPS 目录重定向/证书边界；实板组件更新；已安装 1.2.2 经线上目录升级到未来更高版本；数小时/数天长期运行。已知未关闭问题：H03、H04（上位机），F06、F07（固件）。

**固件注意：** 1.0.1 是离线验证候选。板端写入路径关闭（`hardware_writes=false`，未声明更新能力）。不要对工作中的板卡强刷裸 BIN/HEX 或改动 BOOT 选项；维护者必须按本板专用 SWD 流程操作。使用前请读[固件 README](03_板卡/L1/V1-mini/固件/README.md)（[English](03_板卡/L1/V1-mini/固件/README.en.md)）。

## 文档

- [软件使用说明](10_用户手册/01_软件使用说明.md)（[English](10_用户手册/en-US/software.md)）
- [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）
- [安装、更新与恢复说明](docs/install-update.zh-CN.md)
- [板卡兼容表](docs/board-compatibility.zh-CN.md)
- [固件 README](03_板卡/L1/V1-mini/固件/README.md)（[English](03_板卡/L1/V1-mini/固件/README.en.md)）
- [已签名的 Stable 软件更新清单](distribution/software/stable.json)
- [更新日志](CHANGELOG.zh-CN.md) · [分享说明](docs/share.zh-CN.md)

## 仓库结构

| 路径 | 内容 |
|---|---|
| `01_通用上位机/源码/` | Windows 上位机源码（Python 3.13 / PySide6 6.12）：协议、采集、记录、标定、软件更新/扩展中心、固件中心、测试与安装器源码 |
| `01_通用上位机/主题/` | 六套主题 JSON 文件 |
| `03_板卡/L1/V1-mini/固件/` | L1 V1-mini 固件 1.0.1 候选源码、测试及双语文档 |
| `09_发布/板端/L1/V1-mini/1.0.1/` | 已跟踪的候选 `firmware.bin` 与 `firmware.hex` |
| `10_用户手册/` | 中文帮助页、`en-US/` 英文页以及 `帮助索引.json` |
| `12_软件更新分发/` | 维护者软件更新离线工具与双语说明（密钥/签名/验签；不存放私钥） |
| `distribution/software/` | 已签名的官方 Stable 软件更新清单（序号 1；生产公钥） |
| `SCH/`、`PCB/` | 空占位目录（`.gitkeep`）；不包含硬件设计文件 |

## 关键词 / Keywords

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## 访问与许可

本仓库为公开仓库：任何人都可以查看源码并下载发布物。项目尚未选定开源许可证。见 [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) 与 [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt)；第三方组件仍适用其各自许可证。
