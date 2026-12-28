# ArrayReader — 面向 Windows 的无源电阻传感器阵列读出工具

[English](README.md) · 简体中文

**ArrayReader** 用于读取无源电阻传感器阵列，并在 Windows 上实时显示为电阻热图。板卡输出电阻（R16）；当提供与传感器匹配的标定曲线时，上位机可由电阻估算压力。项目以 **L1 V1-mini 12 × 12** 读出板为目标，也提供用于开发的离线 SIM 配置。

![ArrayReader 主窗口：12 × 12 电阻热图、选中点读数和状态栏（模拟数据）](docs/images/arrayreader-main-zh-CN.png)

## 下载

当前发布为 **ArrayReader 1.3.0**（Windows x64，2026-12-28）。旧 1.2.2 发布保持原样。见[全部发布](https://github.com/hachimi-auv/ArrayReader/releases)或[最新发布](https://github.com/hachimi-auv/ArrayReader/releases/latest)。

| 下载 | 说明 | 字节数 |
|---|---|---:|
| [ArrayReader-1.3.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64-setup.exe) | Windows x64 安装包（改版简体中文 / English 向导）；多数用户建议选这个 | 52,402,080 |
| [ArrayReader-1.3.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64.zip) | Windows x64 便携包。请完整解压，保持 `_internal` 与 `ArrayReader.exe` 同级 | 75,503,112 |
| [fw-L1-V1-mini-v1.0.1 发布](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini 固件 1.0.1 候选：`firmware.bin`（56,128 字节）与 `firmware.hex`（157,963 字节） | — |

本页附安装器与便携 ZIP，变更摘要见下。已签名的 Stable 软件更新清单发布在 `distribution/software/stable.json`，是在线更新提供项的权威列表；使用软件专用生产公钥 `arrayreader-software-prod-2026`（指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）验签，当前序号、签发与到期时间见该签名文件。

主要下载的 SHA-256：

- 安装器：`d597af47d13b88c1b5ff367cc63288e710ff9591e2480e0766eabc9f991fc7d3`
- 便携 ZIP：`68f3da4e92dc3741a61244eb3eb06810cedc035fe8816f5d9cebff9621ca42ed`
- 包内 `ArrayReader.exe`：`19e082e9353f03b1034240ba3a0917b67d07cd31a76e6ecb3ad5e89c9b22fd47`

这些包没有代码签名，Windows 可能显示 SmartScreen 提示，请先核对 SHA-256 再运行。安装器已由 Inno Setup 6 编译，但未在干净机器上实际安装、升级或卸载。若不想用安装器，可用便携包。

## 1.3.0 的变更

- **圆角工作台与 VS Code 式页签**：稳定视图 ID 排成单行圆角页签，支持拖动重排、固定、关闭、重新打开最近关闭、溢出与右键菜单。切换页签不切板、不重启采集或重发命令；按住 Ctrl 可用 Ctrl+Tab / Ctrl+Shift+Tab 轮换，松开或失焦即结束，并保留 Ctrl+W、Ctrl+Shift+T 与页签键盘焦点及无障碍描述。
- **圆角活动栏与设备侧栏两态**：按使用频率排序的活动栏具有 44×43 命中区、44 px 中心距、23 px 图标、32×32 圆角悬停底与强调色选中竖线；收起时是带“设备”恢复入口的独立圆角窄条，展开时与设备树共用外圆角。中央卡片、页签、左右双组欢迎页、可滚动检查器、可折叠输出与分组状态栏均为圆角。
- **多板“停止全部”**：独立于“停止当前板”。打开菜单时记录稳定设备键及采集会话/本次启动身份，菜单与动作共用同一份清单并在触发前重新核对。新接入、等数量换板、同板新会话、目标失联或只报告项变化时取消本次操作、记录前后清单并提示重新确认；绝不向新出现的目标补发 STOP。停止中/未确认项只报告且不计入可停止数量；单板停止保持独立、不结束独立录制、不向回放/空闲板发命令。
- **双语顶栏与窄屏**：520–1366 宽度按真实字体、图标、边距与完成布局后的矩形分配。来源、目标尾号与停止当前板始终优先；搜索逐级缩短，主题/帮助/记录/开始按需进入“更多”，固件保留短入口与完整提示。修正英文 `Commands` 与 `FWD`/`REV` 仪器用语；方向控件使用 `Row TX / Col RX` 与 `Col TX / Row RX` 短标签并提供完整方向提示。
- **小窗修整**：演示/记录回放与后台采集并存时，只有实测完整后台文案放不下，停止按钮才改用 `Stop #9191 (BG)` / `停止 #9191（后台）`，保留 Stop、完整目标尾号、后台标识、完整提示/无障碍含义且不改变 STOP。520×360（包括日志展开）时坏点数量进入独立页脚，矩阵尺寸/方向/来源说明移入详情与提示，色标、单位与上下界保持可见，最小窗口保持 520×360。
- **改版安装向导**：现代浅色双语向导，七档 DPI 的圆角品牌侧图与页头小图，无烘焙文字。新装显示欢迎页；升级/修复可返回安装位置页并沿用上一位置预填。选项页复用原生顶部说明并按可用高度重排；完成页仅在正常完成时替换正文并保留重启提示。保留升级语言、快捷方式默认不勾选、静默/取消与安装形态语义。
- **兼容与迁移**：协议 1.0、记录格式、固件更新状态机、组件目录规则与固件/组件信任范围保持兼容。1.2.2 及更早发布附件保持不变。1.2.2 及更早用户从本 1.3.0 包手动更新一次；`distribution/software/stable.json` 的已签名 Stable 清单是在线更新提供项的权威列表。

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

1. 从上面下载安装器或便携 ZIP。便携 ZIP 请完整解压出 `ArrayReader-1.3.0-win-x64` 文件夹，不要只取出裸 EXE。
2. 运行 `ArrayReader.exe`。首次启动在欢迎页选择简体中文或 English；之后可在“设置 → 语言”或 Ctrl+Shift+P → “语言 / Language”切换。
3. 没有硬件时，可用演示 / 模拟配置：程序能显示生成的矩阵，并可离线记录、回放。
4. 使用 L1 V1-mini 板时，先读 [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）。选择固件前核对板型标识和硬件修订版。
5. 需要从源码运行？使用 Windows x64、CPython 3.13.15 与 `01_通用上位机/源码/requirements.lock.txt`，然后执行 `python -B 01_通用上位机/源码/main.py`。详见[源码说明](01_通用上位机/源码/README.md)。

## 当前硬件与兼容性

L1 V1-mini 为 12 × 12 读出板：12 根行线、12 根列线、24 个端口，仅正向行发列收，读出方案为 `ctia_adc`。本树固件为 1.0.1（`build_id dual01-1.0.1`，协议 1.1）。SIM 板（model 0xFF01）是虚拟板，只用于模拟和回放。其他板型或修订版默认未登记，不能控制。经签名的外部板卡支持包是扩展输入，不等于新增正式支持的硬件；必须匹配设备报告的板型身份、协议、映射、固件范围和上位机范围，且不会开启真实硬件写入。

表格、规则和事实来源见[板卡兼容表](docs/board-compatibility.zh-CN.md)。

## 已验证与未验证

1.3.0 本地源码级离线测试已验证：

- 完整上位机套件：31 个测试文件、218/218 可计数用例；术语检查通过，60 秒双板 soak 通过，离屏几何 288 个组合全部通过。新增界面套件：工作台 9/9、UI02 返修 4/4、UI03 返修 5/5、小窗 3/3、模拟界面 3/3；安装器状态/源码 UI01 4/4 与 4/4、UI02 3/3 与 3/3；安装器静态 48/48。
- 双语、品牌、软件更新入口 01/02/03 与更新扩展 01–04 套件均通过。共享契约 65/65（软件 29、组件 22、更新服务 12、固件 2）另有 2 项额外检查；1354 对双语资源键（使用 1050）与 10 对帮助页；668 个文档字符串与 790 个注释块；中英自检各 10/10。
- 1.3.0 包：解压后的 `ArrayReader.exe` 报告 `ArrayReader 1.3.0 (2026-12-28) protocol 1.0`，大小 6,764,777 字节（SHA-256 `19e082e9353f03b1034240ba3a0917b67d07cd31a76e6ecb3ad5e89c9b22fd47`）；中英自检各 10/10；ZIP 339 个条目 CRC 全通过且均以 `ArrayReader-1.3.0-win-x64/` 开头；安装器 ProductVersion 为 1.3.0，未签名。
- 固件 1.0.1：核心 328 项、扫描 76 项通过；67 帧轨迹（30 条主机请求、37 条应答、37 个用例）；双语注释改动前后 BIN/HEX 相同。构建成功不等于实板验证。

未验证：真实 L1 板卡、USB/UART 传输、物理热插拔、测量精度或长期稳定性；实际运行安装器安装/升级/卸载和 SmartScreen 行为；改版向导在不同 DPI、长文本、静默/取消/卸载及真实系统首次启动语言下的表现；真实显示器上的混合 DPI；macOS/Linux/arm64；真实 HTTPS 目录重定向/证书边界；实板组件更新；已安装 1.2.2 客户端经官方 Stable 目录端到端发现并下载 1.3.0；数小时/数天长期运行。已知未关闭问题：H03、H04（上位机），F06、F07（固件）。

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
| `distribution/software/` | 已签名的官方 Stable 软件更新清单（生产公钥） |
| `SCH/`、`PCB/` | 空占位目录（`.gitkeep`）；不包含硬件设计文件 |

## 关键词 / Keywords

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## 访问与许可

本仓库为公开仓库：任何人都可以查看源码并下载发布物。项目尚未选定开源许可证。见 [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) 与 [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt)；第三方组件仍适用其各自许可证。
