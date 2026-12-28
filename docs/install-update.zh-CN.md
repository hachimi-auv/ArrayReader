# 安装、更新与恢复说明

[English](install-update.md) · 简体中文

> 当前发布：**ArrayReader 1.3.0**（Windows x64，2026-12-28）。安装器与便携 ZIP 在 GitHub Releases 上。源码检查与包自检已通过；安装器未在干净机器实际安装，真实硬件未验证。旧 1.2.2 发布及附件保持不变。

## 下载与安装

- **安装器（推荐）：**[ArrayReader-1.3.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64-setup.exe)，52,402,080 字节，SHA-256 `d597af47d13b88c1b5ff367cc63288e710ff9591e2480e0766eabc9f991fc7d3`。改版 Inno Setup 6 向导提供简体中文 / English，按用户安装。
- **便携 ZIP：**[ArrayReader-1.3.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64.zip)，75,503,112 字节，SHA-256 `68f3da4e92dc3741a61244eb3eb06810cedc035fe8816f5d9cebff9621ca42ed`。请完整解压 `ArrayReader-1.3.0-win-x64` 文件夹，保持 `_internal` 与 `ArrayReader.exe` 同级。
- **包内 `ArrayReader.exe`（ZIP 内）：**6,764,777 字节，SHA-256 `19e082e9353f03b1034240ba3a0917b67d07cd31a76e6ecb3ad5e89c9b22fd47`。本发布只有安装器与便携 ZIP 两个附件；校验值如上。
- **全部发布：**[github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases)。1.3.0 取代 1.2.2；旧 1.2.2、1.2.1、1.2.0、1.1.0 与 1.0.0 ZIP 作为历史版本仍可查阅。

这些包没有代码签名，Windows 可能显示 SmartScreen 提示。运行前核对 SHA-256（PowerShell：`Get-FileHash .\ArrayReader-1.3.0-win-x64-setup.exe -Algorithm SHA256`）。安装器已编译，但实际安装、升级、卸载尚未验证；便携 ZIP 可作为替代。

## 1.3.0 的变更

- 圆角工作台与 VS Code 式页签、圆角活动栏与设备侧栏两态，以及圆角卡片、欢迎页、检查器、输出与状态栏。切换页签不切板、不重启采集或重发命令；多板“停止全部”记录目标快照、触发前重新核对，目标变化时取消并给出前后清单。
- 双语顶栏按实际布局矩形分配 520–1366 宽度；小窗修整在 520×360 时把坏点数量移入独立页脚。安装向导改版为现代浅色双语流程，具有按 DPI 缩放的品牌图、欢迎/位置/选项/完成页、可重排的选项说明与安全的重启提示。
- 协议 1.0、记录格式与固件/组件信任未变；没有新固件。1.2.2 及更早发布附件保持可用。

## 软件更新与迁移

- 1.2.2 已包含常驻软件更新入口、内置生产软件公钥（`arrayreader-software-prod-2026`，指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）与官方 Stable 源。1.2.1 及更早用户应从上面的 1.3.0 安装器或便携 ZIP 手动更新一次。已安装的 1.2.2 可打开“软件更新”、启用联网检查并访问已签名 Stable 清单，该清单现已提供 1.3.0（序号 2，签发 2026-12-28，到期 2027-06-26）。
- 启动 1.3.0 后，从底栏状态入口、Ctrl+Shift+P 或设置/主题对话框打开“软件更新…”；勾选“允许联网检查更新”（默认不联网），选择“恢复官方源”并点“立即检查”。`distribution/software/stable.json` 的已签名 Stable 清单是在线更新提供项的权威列表，包括当前是否提供新版。
- 只有用户点击“下载并核验”后应用才下载并校验新的安装器或 ZIP；不会自动运行安装器或安装。Beta 未开通。

## 首次启动和语言选择

- 首次启动时欢迎页提供简体中文 / English。之后可在“设置 → 语言”或 Ctrl+Shift+P → “语言 / Language”中切换。持久偏好为 `settings.ini` 的 `ui/language`。
- 仅本次运行：添加 `--lang zh-CN` 或 `--lang en-US`。非法值不会修改已保存的偏好。
- 优先级：本次运行显式指定的 `--lang` → 安装升级时的显式覆盖 → 已保存偏好 → 安装初值 → 系统语言 → 英文。
- 安装向导语言选择源码位于 `01_通用上位机/源码/installer/`（Inno Setup 6）。向导使用 jrsoftware/issrc 的 `ChineseSimplified.isl`（非官方翻译）及自带的默认英文消息；该文件已包含以复现安装器构建。

## 从源码运行

环境：Windows x64、CPython 3.13.15。依赖锁定文件是 `01_通用上位机/源码/requirements.lock.txt`（PySide6 6.12.0、numpy 2.5.3、pyserial 3.5、cryptography 51.0.1、openpyxl 3.1.5、Pillow 12.3.0、pyinstaller 6.22.3、pyinstaller-hooks-contrib 2026.8）。

```powershell
python -m pip install -r 01_通用上位机/源码/requirements.lock.txt
python -B 01_通用上位机/源码/main.py
python -B 01_通用上位机/源码/main.py --self-check
```

自检只使用内置虚拟板，不会打开任何串口。其余参数见[源码说明](../01_通用上位机/源码/README.md)。

## 更新与扩展状态

| 项目 | 状态 |
|---|---|
| 上位机软件 | 更新中心支持本地文件或 HTTPS 的签名目录、Stable（默认）与自愿开启的 Beta、语义版本/平台/协议检查、用户显式下载且不自动安装。已配置官方 Stable 源与软件专用生产公钥，并已发布已签名的 Stable 清单（序号 2 登记 1.3.0）；默认不联网，检查与下载须显式授权。Beta 未开通。 |
| 板卡支持包 | L1 V1-mini 与 SIM 资源内置并可离线使用。可从离线 `.arboard` 或签名目录导入；校验签名、摘要、主机/协议/固件范围、板型身份与撤回。采集中锁定当前版本，暂存版本需显式确认。生产板卡目录未配置；外部包不等于新增正式实板验证。 |
| 固件（L1 V1-mini） | `hardware_writes=false`、`update_capability: none_declared`，不支持真实写入或烧写。既有固件中心目录校验保留，但生产信任库为空。 |

- 上位机不会自动下载或安装更新。1.2.2 及后续版本已内置软件专用生产公钥并发布已签名 Stable 清单 `distribution/software/stable.json`；固件/组件生产信任仍独立且为空。不要把 GitHub 令牌或其他凭据嵌入客户端。
- 仍可在“软件更新”中选择自定义本地文件或 HTTPS 目录，但必须是受信任的签名目录。官方 Stable 源已预配置；Beta 未开通。签名私钥由维护者离线保管，绝不进入客户端或仓库。
- 升级上位机时，从 GitHub Releases 下载新的安装器或 ZIP，并保留录制文件和 `settings.ini`。软件回退到旧版需要手动保留上一份完整 onedir 目录。扩展中心支持回退板卡支持包和恢复内置版本。

## 回退与恢复

- 上位机软件：关闭程序，保留录制文件和 `settings.ini`，回到上一份完整的 onedir 目录或源码快照。没有已验证的自动回滚或安装器回退路径；软件更新中心不会替换正在运行的安装。
- 板卡支持包：在扩展中心选择先前已验证且兼容的版本，或选择“恢复内置”。暂存版本须在采集/记录/回放结束后由用户显式确认。不会更改真实硬件写入。
- 固件：L1 V1-mini 没有受支持的软件更新或烧写路径。维护者做任何有线恢复前必须先核对板型标识和硬件修订版。不要强刷裸 BIN/HEX，不要改 BOOT 选项，也不要写入其他板型的镜像。
- 若出现任何异常（意外文件、版本或板型不对、检查失败、写入中断），立即停止；不要继续烧写，也不要将设备用于测量。保留证据并联系维护者。
