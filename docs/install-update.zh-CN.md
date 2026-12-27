# 安装、更新与恢复说明

[English](install-update.md) · 简体中文

> 当前发布：**ArrayReader 1.1.0**（Windows x64，2026-12-27）。安装器与便携 ZIP 在 GitHub Releases 上。源码检查与包自检已通过；安装器未在干净机器实际安装，真实硬件未验证。

## 下载与安装

- **安装器（推荐）：**[ArrayReader-1.1.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/ArrayReader-1.1.0-win-x64-setup.exe)，51,184,927 字节，SHA-256 `8c7ddeca5439cf3531b42d57fa5c4a3b75af9468436b4d44ae3b561c59cb22ca`。Inno Setup 6 向导提供简体中文 / English，按用户安装。
- **便携 ZIP：**[ArrayReader-1.1.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/ArrayReader-1.1.0-win-x64.zip)，74,628,678 字节，SHA-256 `e576bfcec35aff56c3c1f2e38accd55552fb2fcd9f406c609528ec0450b38b8a`。请完整解压 `ArrayReader-1.1.0-win-x64` 文件夹，保持 `_internal` 与 `ArrayReader.exe` 同级。
- **校验值：**[SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/SHA256SUMS.txt)。包内 `ArrayReader.exe` 为 6,418,824 字节，SHA-256 `d17c0a591aa14a7a929204bd44aa3ff5db502b50da99ba9bf58a9858b1bceced`。
- **全部发布：**[github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases)。旧 1.0.0 ZIP 是历史归档，1.1.0 已取代它。

这些包没有代码签名，Windows 可能显示 SmartScreen 提示。运行前核对 SHA-256（PowerShell：`Get-FileHash .\ArrayReader-1.1.0-win-x64-setup.exe -Algorithm SHA256`）。安装器已编译，但实际安装、升级、卸载尚未验证；便携 ZIP 可作为替代。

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

## 更新状态

| 步骤 | 状态 |
|---|---|
| 版本查询 | 源码已实现：从设备 INFO 读取固件版本；真实 USB/UART 未测。 |
| 下载 | 只从已验收的签名源下载。生产信任库没有密钥，因此未配置正式目录。 |
| 离线验证 | 有签名与摘要校验；内部证据只使用测试源，永不进入生产信任。 |
| 实际烧写 | L1 V1-mini 的 `hardware_writes=false` 且 `update_capability: none_declared`，不支持。 |

- 上位机或固件都没有自动更新。`11_固件分发/trust/production_trust.json` 的 `keys` 列表为空；没有已签名的生产目录。不要把 GitHub 令牌或其他凭据嵌入客户端。
- 对新版上位机，从 GitHub Releases 下载新的安装器或 ZIP，并保留录制文件和 `settings.ini`。不要原地覆盖正在运行的安装。

## 回退与恢复

- 上位机软件：关闭程序，保留录制文件和 `settings.ini`，回到上一份完整的 onedir 目录或源码快照。没有已验证的安装器回退路径。
- 固件：本轮 L1 V1-mini 没有受支持的软件更新或烧写路径。维护者做任何有线恢复前必须先核对板型标识和硬件修订版。本轮未执行、也未验证任何实板烧写流程；不要强刷裸 BIN/HEX，不要改 BOOT 选项，也不要写入其他板型的镜像。
- 若出现任何异常（意外文件、版本或板型不对、检查失败、写入中断），立即停止；不要继续烧写，也不要将设备用于测量。保留证据并联系维护者。
