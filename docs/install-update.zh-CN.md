# 安装、更新与恢复说明

[English](install-update.md) · 简体中文

> 当前发布：**ArrayReader 1.2.1**（Windows x64，2026-12-27）。安装器与便携 ZIP 在 GitHub Releases 上。源码检查与包自检已通过；安装器未在干净机器实际安装，真实硬件未验证。旧 1.2.0 发布及附件保持不变。

## 下载与安装

- **安装器（推荐）：**[ArrayReader-1.2.1-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64-setup.exe)，51,880,018 字节，SHA-256 `5e2539c616eca5f9d8c699c42079a51a08ba2e538bb0064e804b78deca87d27d`。Inno Setup 6 向导提供简体中文 / English，按用户安装。
- **便携 ZIP：**[ArrayReader-1.2.1-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64.zip)，75,351,475 字节，SHA-256 `bcb1ac0c7d3f8b65f159ecd4293bd11336771ea450a089a6b6d98e1f9f0f0832`。请完整解压 `ArrayReader-1.2.1-win-x64` 文件夹，保持 `_internal` 与 `ArrayReader.exe` 同级。
- **校验值：**[SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/SHA256SUMS.txt)。包内 `ArrayReader.exe` 为 6,659,882 字节，SHA-256 `9dd75adb21b65b5b9679da26ac1764c6d862d22a68994864194a9e3e0ef0b8b6`。
- **全部发布：**[github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases)。1.2.1 取代 1.2.0；旧 1.2.0、1.1.0 与 1.0.0 ZIP 作为历史版本仍可查阅。

这些包没有代码签名，Windows 可能显示 SmartScreen 提示。运行前核对 SHA-256（PowerShell：`Get-FileHash .\ArrayReader-1.2.1-win-x64-setup.exe -Algorithm SHA256`）。安装器已编译，但实际安装、升级、卸载尚未验证；便携 ZIP 可作为替代。

## 1.2.1 的修复

- 仿真压力按 START 后的真实经过时间推进，不再按帧序号，因此 500 Hz 与 10 Hz 在同一绝对时刻一致，较低采样率的相邻帧变化更大。
- 左侧栏 11 个按钮按主题文字色重绘；字体、按钮/输入框高度与输入框边框统一（Segoe UI / Microsoft YaHei UI 13 px；离屏实测顶栏按钮 28 px、下拉框/输入框 24 px）。
- 安装器不继承上次的附加任务选择，桌面快捷方式任务默认不勾选；协议 1.0、记录格式和更新逻辑未变；没有新固件。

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
| 上位机软件 | 更新中心支持本地文件或 HTTPS 的签名目录、Stable（默认）与自愿开启的 Beta、语义版本/平台/协议检查、用户显式下载且不自动安装。生产目录与生产信任未配置；默认不联网。 |
| 板卡支持包 | L1 V1-mini 与 SIM 资源内置并可离线使用。可从离线 `.arboard` 或签名目录导入；校验签名、摘要、主机/协议/固件范围、板型身份与撤回。采集中锁定当前版本，暂存版本需显式确认。生产板卡目录未配置；外部包不等于新增正式实板验证。 |
| 固件（L1 V1-mini） | `hardware_writes=false`、`update_capability: none_declared`，不支持真实写入或烧写。既有固件中心目录校验保留，但生产信任库为空。 |

- 上位机不会自动下载或安装更新。`11_固件分发/trust/production_trust.json` 的 `keys` 列表为空；没有已签名的生产软件、板卡或固件目录。不要把 GitHub 令牌或其他凭据嵌入客户端。
- 如要配置软件更新目录，请在更新中心使用你信任的签名目录（本地文件或 HTTPS）。签名目录只对所选通道和兼容平台提供内容；生产部署仍需受控签名密钥与已发布的 HTTPS 源。
- 升级上位机时，从 GitHub Releases 下载新的安装器或 ZIP，并保留录制文件和 `settings.ini`。软件回退到旧版需要手动保留上一份完整 onedir 目录。扩展中心支持回退板卡支持包和恢复内置版本。

## 回退与恢复

- 上位机软件：关闭程序，保留录制文件和 `settings.ini`，回到上一份完整的 onedir 目录或源码快照。没有已验证的自动回滚或安装器回退路径；软件更新中心不会替换正在运行的安装。
- 板卡支持包：在扩展中心选择先前已验证且兼容的版本，或选择“恢复内置”。暂存版本须在采集/记录/回放结束后由用户显式确认。不会更改真实硬件写入。
- 固件：L1 V1-mini 没有受支持的软件更新或烧写路径。维护者做任何有线恢复前必须先核对板型标识和硬件修订版。不要强刷裸 BIN/HEX，不要改 BOOT 选项，也不要写入其他板型的镜像。
- 若出现任何异常（意外文件、版本或板型不对、检查失败、写入中断），立即停止；不要继续烧写，也不要将设备用于测量。保留证据并联系维护者。
