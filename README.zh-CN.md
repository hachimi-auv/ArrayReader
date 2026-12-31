# ArrayReader — 面向 Windows 的无源电阻传感器阵列读出工具

[English](README.md) · 简体中文

<p align="center">
  <a href="https://hachimi-auv.github.io/ArrayReader/">
    <img src="docs/images/arrayreader-web-button-zh-CN.png" alt="打开 ArrayReader 网页版" width="340">
  </a>
</p>

**ArrayReader** 用于读取无源电阻传感器阵列，并在 Windows 上实时显示为电阻热图。板卡输出电阻（R16）；当提供与传感器匹配的标定曲线时，上位机可由电阻估算压力。项目以 **L1 V1-mini 12 × 12** 读出板为目标，也提供用于开发的离线 SIM 配置。

![ArrayReader 主窗口：圆角 HRS 薰衣草主题工作台，含 12 × 12 电阻热图、共享时间轴与选中点检查器（模拟数据）](docs/images/arrayreader-main-zh-CN.png)

## 在线使用

[打开 ArrayReader 网页版](https://hachimi-auv.github.io/ArrayReader/)——在电脑浏览器中使用模拟板或 Web Serial 连接本地读出板的工作台，无需安装桌面版或注册账号：可选择模拟板或连接本地读出板、查看热图、复用传感器档案、保存记录并下载 CSV。

- 建议使用 Windows 桌面版 Chrome 或 Edge。连接真实板卡需要安全上下文（HTTPS 站点或 localhost）下的 Web Serial；首次连接时请在浏览器提示中手动选择串口。浏览器不支持 Web Serial 时，仍可使用模拟板、档案、回放和 CSV 导出。
- 实验数据、传感器档案与记录默认保存在本机浏览器；网页版不需要账号，没有遥测或后端，也不会上传您的数据。清除站点数据或更换浏览器/设备不会带走本地内容；需要保留的内容请及时导出。
- 长时间采集、固件操作和桌面版专属功能建议继续使用桌面版；桌面版下载与手册仍见[下载](#下载)和[文档](#文档)。

## 硬件设计文件 — L1 V1-mini

**L1 V1-mini 12 × 12** 板卡的可编辑嘉立创 EDA 专业版（EasyEDA Pro）设计文件已发布在 `hardware/L1/V1-mini/`。**这是设计验证版：尚未实板验收，不是可直接量产的成品。**

- [完整工程与硬件说明](hardware/L1/V1-mini/README.zh-CN.md)——如何打开文件夹化工程、接口与引脚映射、装配注意事项及固件兼容性。
- [原理图（SCH）](SCH/README.zh-CN.md)——五张图页：MCU、PHY、激励前端、读出前端与电源。
- [PCB](PCB/README.zh-CN.md)——PCB 源码与完整工程入口。

**固件注意：**已发布的 1.0.1 固件候选对应旧布线，与这些硬件设计文件**不兼容**，不要烧录到本板。`layout01-1.0.2` 适配仅是一份未发布的本地候选，只有离线证据，尚未实板验证。当前引脚映射见[硬件说明](hardware/L1/V1-mini/README.zh-CN.md)。

## 下载

当前发布为 **ArrayReader 1.3.3**（Windows x64，2026-12-31）。旧 1.3.2 发布保持原样。见[全部发布](https://github.com/hachimi-auv/ArrayReader/releases)或[最新发布](https://github.com/hachimi-auv/ArrayReader/releases/latest)。

| 下载 | 说明 | 字节数 |
|---|---|---:|
| [ArrayReader-1.3.3-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.3/ArrayReader-1.3.3-win-x64-setup.exe) | Windows x64 安装包（简体中文 / English 向导）；多数用户建议选这个 | 54,783,162 |
| [ArrayReader-1.3.3-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.3/ArrayReader-1.3.3-win-x64.zip) | Windows x64 便携包。请完整解压，保持 `_internal` 与 `ArrayReader.exe` 同级 | 78,042,404 |
| [fw-L1-V1-mini-v1.0.1 发布](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini 固件 1.0.1 候选：`firmware.bin`（56,128 字节）与 `firmware.hex`（157,963 字节） | — |

本页附安装器与便携 ZIP，变更摘要见下。已签名的 Stable 软件更新清单发布在 `distribution/software/stable.json`，是在线更新提供项的权威列表；使用软件专用生产公钥 `arrayreader-software-prod-2026`（指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）验签。当前清单为序号 5，签发 2026-12-31T08:59:07Z，有效期至 2027-06-29T08:59:07Z，登记 1.3.3 安装器与便携 ZIP；1.3.3 已通过已签名清单开放在线更新。

主要下载的 SHA-256：

- 安装器：`317c932d859a2047d1150439af30614b675e03d2dfcf35afbb12a429f482e25f`
- 便携 ZIP：`a3c5796043430db5a03f54e2e56318e52d778be9becce044aff05f5b51b9a2de`
- 包内 `ArrayReader.exe`：`607ea5badb296581bc97c8409cb283d7ba737078e83b05c5c3b593338b41297f`

这些包没有代码签名，Windows 可能显示 SmartScreen 提示，请先核对 SHA-256 再运行。安装器已由 Inno Setup 6.7.3 编译，但未在干净机器上实际安装、升级或卸载；候选包实机验收仍待完成。若不想用安装器，可用便携包。

## 1.3.3 的变更

1.3.3 在已发布的 1.3.2 基础上修复安装器升级准备阶段的越界错误，使用新版本号、构建日期 2026-12-31 与新标签；1.3.2 及更早发布资产保持不变。

- **修复升级准备阶段 `Out Of Range`**：Restart Manager `QueryTargetProcesses` 在空目标时不再执行 `Needed - 1` 触发无符号下溢；PID 按实际填充的 `Have` 写入，索引改为有符号整数，空目标直接返回空列表、不进入循环。
- **有界重试与数据不一致阻断**：仅在 `ERROR_MORE_DATA` 时按需扩容，最多重试 8 次；`Needed=0`、`Needed>4096`、`Have>容量` 或记录不足均按数据不一致（错误码 13）在复制文件前阻断；重试耗尽返回 234。
- **会话所有权与安全清理**：`EndRmSession` 先清空句柄再结束会话；空结果、失败、异常、不一致与重试耗尽时由查询函数结束会话，仅非空成功保留句柄供确认后的旧版 `RmShutdown` 使用。退出、重试与取消路径都安全关闭会话；查询失败绝不当作空闲。
- **异常不吞错、不绕过检查**：查询异常返回错误码 12200，并转为双语阻断提示（`CloseCheckException` / `CloseCheckInconsistent` / `CloseCheckUnavailable`）；`PrepareToInstall` 为初始查询与关闭协议增加保护，交互模式可重试或取消，静默模式直接阻断。仍不强制杀进程、不跳过检查、不启用退出自动安装。
- **版本与兼容性**：应用版本、构建元数据、手册与更新日志升至 1.3.3；协议 1.0、记录格式、固件更新状态机、组件目录规则以及固件/组件信任范围未变；没有新固件。1.3.3 未代码签名。双语注释审计未完全通过（2,747 个文档字符串中 2,743 个、3,687 个注释块中 2,362 个；为工作台 01 的既有缺口），不影响运行行为，未放宽产品断言。详见 [CHANGELOG.zh-CN.md](CHANGELOG.zh-CN.md)。

## 能用来做什么

- 通过 L1 V1-mini 读出板读取 **12 × 12 无源电阻传感器阵列**（12 根行线、12 根列线），显示热图、选中点读数和时序曲线。
- 记录、回放并导出数据（原始帧、索引、温度事件、矩阵与选点 CSV）。CSV 导出向导支持长记录，并可将结果流式写入所选目录，不发布草稿，也不改变当前回放或选点状态。
- **传感器库、档案与接线**：保存可复用传感器档案，一次性加载接线、曲线版本与电阻设置；浏览传感器库；通过手工编辑或可选划线辅助识别，将板端端口映射到传感器行/列；并记录逐行列线阻、R₀ 基线与临时调零。补偿保持关闭，线阻只记录不扣减；12×12 板可呈现带确认未接通道的 9×9 逻辑阵列。
- **工作台与仿真**：板卡中心用于选择并启动模拟板；自定义整帧率编辑器；应用内教程；左侧活动栏与字号缩放；共享时间轴、上下文提示与离线帮助。
- 导入传感器标定曲线；只有曲线与传感器匹配时才把电阻换算为压力，未标定点会明确显示。
- MCU 芯片温度与传感器温度分开显示（L1 V1-mini 只有 MCU 结温，传感器温度未配备）。
- **软件更新中心**：支持本地文件或 HTTPS 的签名目录以及官方 Stable 源；Stable（默认）与自愿开启的 Beta；按语义版本、平台和协议筛选；下载显示流式进度，支持取消/重试及缓存/篡改检查；下载与安装由用户控制，并支持可选的第三档后台下载与非模态底栏（第四档退出时安装保持禁用）。已配置软件生产公钥与签名 Stable 清单；默认不联网，仅显式授权后才请求；每次正常冷启动检查一次、不弹窗，仅在选择第三档且应用空闲时后台下载；Beta 未开通。
- **扩展中心**：内置 L1 V1-mini 与 SIM 支持资源，断网首启可用；可从离线 `.arboard` 或签名目录导入并校验板卡支持包（签名、摘要、兼容性），支持更新、回退、禁用与恢复内置。采集中锁定当前版本；暂存版本只有用户显式确认才会启用。
- 固件中心：签名目录流程、下载校验和模拟更新器；不会对 L1 做真实固件写入。
- 同一窗口、同一程序：简体中文与 English 运行时切换；14 套内置主题（另有跟随系统）与可搜索的主题选择器/预览；文件/编辑/视图/设备/仿真/转到/帮助菜单、命令搜索、共享时间轴、上下文提示与离线帮助；SMIL 标识素材和固定多尺寸应用图标。
- 离线 SIM 配置（24 × 40、32 × 32、100 × 100 以及小型测试夹具）让没有板卡时也能体验界面。

## 快速开始

1. 从上面下载安装器或便携 ZIP。便携 ZIP 请完整解压出 `ArrayReader-1.3.3-win-x64` 文件夹，不要只取出裸 EXE。
2. 运行 `ArrayReader.exe`。首次启动在欢迎页选择简体中文或 English；之后可在“设置 → 语言”或 Ctrl+Shift+P → “语言 / Language”切换。
3. 没有硬件时，可在板卡中心或欢迎页选择模拟板并显式启动；应用内教程会带您完成第一张热图。也可从“示例”菜单打开离线演示。
4. 使用 L1 V1-mini 板时，先读 [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）。选择固件前核对板型标识和硬件修订版。
5. 需要从源码运行？使用 Windows x64、CPython 3.13.15 与 `01_通用上位机/源码/requirements.lock.txt`，然后执行 `python -B 01_通用上位机/源码/main.py`。详见[源码说明](01_通用上位机/源码/README.md)。

## 当前硬件与兼容性

L1 V1-mini 为 12 × 12 读出板：12 根行线、12 根列线、24 个端口，仅正向行发列收，读出方案为 `ctia_adc`。[硬件设计文件](hardware/L1/V1-mini/README.zh-CN.md)为设计验证版布线；本树中的 1.0.1 固件候选（`build_id dual01-1.0.1`，协议 1.1）对应旧布线，与它**不兼容**。本仓库尚无针对该公开布线的实板验证固件。SIM 板（model 0xFF01）是虚拟板，只用于模拟和回放。其他板型或修订版默认未登记，不能控制。经签名的外部板卡支持包是扩展输入，不等于新增正式支持的硬件；必须匹配设备报告的板型身份、协议、映射、固件范围和上位机范围，且不会开启真实硬件写入。

表格、规则和事实来源见[板卡兼容表](docs/board-compatibility.zh-CN.md)。

## 已验证与未验证

1.3.3 经本地源码级/离线测试与打包检查验证：

- **安装器回归**：安装器越界01 新增 8 项与既有安装器相关套件共 66/66 通过；安装器源码静态检查 83/83；完整 `.iss` 通过隔离 ISCC 语法编译。真实 Inno Setup 6.7.3 + Restart Manager 查询探针在修复前复现空目标 `Out Of Range`，修复后空/无 EXE/1/3 占用分别返回 `0/0/1/3`（rc 0），占用进程正常退出后复查均为 0。以上为本地/隔离验证，不是真实用户安装验收。
- **静态与资源**：4,092 个双语资源键；17 条帮助条目与 17 个英文帮助页；源码、stage 与解压包层面的中英自检各 10/10（共六次）。**双语注释审计未完全通过**：2,747 个文档字符串中 2,743 个、3,687 个注释块中 2,362 个为双语（工作台 01 新增内容中有 1,325 条英文单语注释与 4 个单语文档字符串）。该质量缺口已记录、不影响运行行为；未放宽产品断言。
- **1.3.3 包**：安装器 54,783,162 字节（SHA-256 `317c932d859a2047d1150439af30614b675e03d2dfcf35afbb12a429f482e25f`）、便携 ZIP 78,042,404 字节（SHA-256 `a3c5796043430db5a03f54e2e56318e52d778be9becce044aff05f5b51b9a2de`）、包内 EXE 8,955,448 字节（SHA-256 `607ea5badb296581bc97c8409cb283d7ba737078e83b05c5c3b593338b41297f`）。EXE 报告 `ArrayReader 1.3.3 (2026-12-31) protocol 1.0`，FileVersion 1.3.3.0；安装器 ProductVersion 1.3.3；两者均为 `NotSigned`。ZIP：375 个条目，CRC 全部通过，所有条目均以 `ArrayReader-1.3.3-win-x64/` 开头，ZIP 与 stage 内容一致。打包侧发布物核对 52 项通过；旧 1.3.2 及更早发布目录（2,989 个文件）逐字节未变。独立核对已确认安装器/ZIP/EXE 的 SHA-256、`SHA256SUMS.txt` 7/7、ZIP CRC/内容一致、stage 自检及 2,989 个文件未变。
- 固件仍为独立编号的 1.0.1 候选；本版没有新固件。构建成功不等于实板验证。

发布验证：host-v1.3.3 的两个附件已匿名下载，大小与 SHA-256 一致；已签名 Stable 清单（序号 5、2,373 字节、SHA-256 `5ccabbd52a2b47a620c1730db9186660a1de14be21029f40e76b5774bf515287`）已匿名读回逐字节一致，并通过生产公钥（`arrayreader-software-prod-2026`）验签；针对声明 1.3.2 目标的正式预检 72/72 项全部通过（含安装版与便携版）。已安装的 1.3.2 可使用官方清单；未实际执行已安装客户端的提示/下载。

未验证：真实 L1 板卡、USB/UART 传输、物理热插拔、测量精度或长期稳定性；实际运行安装器安装/升级/卸载、候选包实机验收（1.3.1→1.3.3、1.3.2→1.3.3、同版修复、`/LOG` 保留、偏好保留/修改、原生向导各 DPI、长路径、静默/取消/重试与首次启动语言）以及 SmartScreen 行为；真实运行实例从 1.3.1/1.3.2 的关闭交接；真实 Restart Manager 多实例/多用户关闭交接及残余文件协议竞态；真实显示器上的混合 DPI；macOS/Linux/arm64；真实 HTTPS 目录重定向/证书边界；实板组件更新；已安装 1.3.2 客户端经官方目录端到端发现、下载并核验 1.3.3（以及 1.3.3 不再提示新版）；工作台 01 轮的真实设备/用户界面联调，包括真实划线手势与线阻/R₀/调零的物理语义（补偿保持关闭）；数小时/数天长期运行；本轮未重跑历史外部 C 共享夹具套件。此前记录的未关闭问题 H03、H04（上位机）与 F06、F07（固件）本轮未单独复测。

**固件注意：** 1.0.1 是离线验证候选。板端写入路径关闭（`hardware_writes=false`，未声明更新能力）。不要对工作中的板卡强刷裸 BIN/HEX 或改动 BOOT 选项；维护者必须按本板专用 SWD 流程操作。使用前请读[固件 README](03_板卡/L1/V1-mini/固件/README.md)（[English](03_板卡/L1/V1-mini/固件/README.en.md)）。

## 文档

- [软件使用说明](10_用户手册/01_软件使用说明.md)（[English](10_用户手册/en-US/software.md)）
- [传感器档案与上电复用](10_用户手册/15_传感器档案与上电复用.md)（[English](10_用户手册/en-US/sensor_profiles.md)）
- [接线映射与划线识别](10_用户手册/14_接线映射与划线识别.md)（[English](10_用户手册/en-US/wiring_mapping.md)）
- [大板接小阵列](10_用户手册/16_大板接小阵列.md)（[English](10_用户手册/en-US/small_array.md)）
- [板卡中心与仿真](10_用户手册/11_板卡中心与仿真.md)（[English](10_用户手册/en-US/boards.md)）
- [自定义整帧率](10_用户手册/13_自定义帧率.md)（[English](10_用户手册/en-US/frame_rate.md)）
- [CSV 导出与长记录](10_用户手册/12_CSV导出与长记录.md)（[English](10_用户手册/en-US/csv_export.md)）
- [使用教程](10_用户手册/17_使用教程.md)（[English](10_用户手册/en-US/tutorial.md)）
- [L1 V1-mini 快速使用卡](10_用户手册/02_L1_V1-mini_快速使用.md)（[English](10_用户手册/en-US/l1.md)）
- [安装、更新与恢复说明](docs/install-update.zh-CN.md)
- [L1 V1-mini 硬件设计文件](hardware/L1/V1-mini/README.zh-CN.md) · [原理图](SCH/README.zh-CN.md) · [PCB](PCB/README.zh-CN.md)
- [板卡兼容表](docs/board-compatibility.zh-CN.md)
- [固件 README](03_板卡/L1/V1-mini/固件/README.md)（[English](03_板卡/L1/V1-mini/固件/README.en.md)）
- [已签名的 Stable 软件更新清单](distribution/software/stable.json)
- [更新日志](CHANGELOG.zh-CN.md) · [分享说明](docs/share.zh-CN.md)

## 仓库结构

| 路径 | 内容 |
|---|---|
| `01_通用上位机/源码/` | Windows 上位机源码（Python 3.13 / PySide6 6.12）：协议、采集、记录、标定、软件更新/扩展中心、固件中心、测试与安装器源码 |
| `01_通用上位机/主题/` | 十四套主题 JSON 文件 |
| `03_板卡/L1/V1-mini/固件/` | L1 V1-mini 固件 1.0.1 候选源码、测试及双语文档 |
| `09_发布/板端/L1/V1-mini/1.0.1/` | 已跟踪的候选 `firmware.bin` 与 `firmware.hex` |
| `10_用户手册/` | 中文帮助页、`en-US/` 英文页以及 `帮助索引.json` |
| `12_软件更新分发/` | 维护者软件更新离线工具与双语说明（密钥/签名/验签；不存放私钥） |
| `distribution/software/` | 已签名的官方 Stable 软件更新清单（生产公钥） |
| `hardware/L1/V1-mini/` | L1 V1-mini 12 × 12 板卡的可编辑嘉立创 EDA 专业版设计文件、硬件说明与设计验证注意事项 |
| `SCH/` | 原理图浏览入口，直达 `hardware/` 下的五张图页 |
| `PCB/` | PCB 浏览入口，直达 `hardware/` 下的 PCB 源码 |

### 本仓库未包含的本地目录

本公开仓库是维护者本地工作区的精选子集。以下三个编号目录按仓库维护规则不随仓库发布：

- `06_传感器与标定/` — 原始测量曲线与标定档案。添加本说明时该目录在本地为空；Git 本身也不跟踪空目录。
- `07_公共资料/` — 第三方器件手册及接口/驱动参考资料；因体积与第三方再分发条件未随仓库发布。
- `08_验证/` — 内部验收记录、日志、截图与本地发布包归档。

`01_通用上位机/源码/` 中的部分 README 会把 `08_验证/...` 作为本地打包或回归证据路径引用；这些路径只存在于维护者本地工作区，不影响已公开源码的构建与使用，也不影响桌面版发布物、固件和网页版。

## 关键词 / Keywords

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## 访问与许可

本仓库为公开仓库：任何人都可以查看源码并下载发布物。项目尚未选定开源许可证。见 [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) 与 [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt)；第三方组件仍适用其各自许可证。
