# 安装、更新与恢复说明

[English](install-update.md) · 简体中文

> 当前发布：**ArrayReader 1.3.1**（Windows x64，2026-12-29）。安装器与便携 ZIP 在 GitHub Releases 上。源码检查与包自检已通过；安装器未在干净机器实际安装，真实硬件未验证。旧 1.3.0 发布及附件保持不变。

## 下载与安装

- **安装器（推荐）：**[ArrayReader-1.3.1-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.1/ArrayReader-1.3.1-win-x64-setup.exe)，52,718,432 字节，SHA-256 `47583ea42e990861c85da82a8ac297cf3f29e7cfcdfeecbfdb982b455d67ec12`。Inno Setup 6.7.3 向导提供简体中文 / English，按用户安装。
- **便携 ZIP：**[ArrayReader-1.3.1-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.1/ArrayReader-1.3.1-win-x64.zip)，75,829,942 字节，SHA-256 `e9e613cf579f5f7b63e9079eb04fa14212182fd8c139d294572c409107ff8673`。请完整解压 `ArrayReader-1.3.1-win-x64` 文件夹，保持 `_internal` 与 `ArrayReader.exe` 同级。
- **包内 `ArrayReader.exe`（ZIP 内）：**7,044,159 字节，SHA-256 `b58cfc1590210fa465f70d56c07239fae5ab5ccb84feefb711f91e8b4f3e6e11`。本发布只有安装器与便携 ZIP 两个附件；校验值如上。
- **全部发布：**[github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases)。1.3.1 取代 1.3.0；旧 1.3.0、1.2.2、1.2.1、1.2.0、1.1.0 与 1.0.0 ZIP 作为历史版本仍可查阅。

这些包没有代码签名，Windows 可能显示 SmartScreen 提示。运行前核对 SHA-256（PowerShell：`Get-FileHash .\ArrayReader-1.3.1-win-x64-setup.exe -Algorithm SHA256`）。安装器已编译，但实际安装、升级、卸载尚未验证；便携 ZIP 可作为替代。

## 1.3.1 的变更

- **安装器与旧实例交接**：修复 `{app}` 展开错误；修正欢迎/选项布局与原生独立复选框；复制前冻结升级身份。按同一用户与目标安装目录识别旧实例，使用新的 `waiting`/`exiting`/`declined` 关闭交接、per-PID 优先、45 秒有界等待、8 秒旧版版本门控、`UNCONFIRMED` 安全中止与非强制 Restart Manager，不强制结束进程。轮次绑定外部关闭请求的失效处理与按轮清理由复修 02 覆盖。
- **退出保护与更新确认**：关闭请求与应用内安装共用固件/目标/保存/提交前检查；确认前冻结板卡、连接、启动、会话与录制身份并在之后复核；`QSettings.sync()` 失败即中止；独立启动器等待原 PID、复核安装器 SHA 后交互启动。
- **软件更新下载**：HTTPS 响应流式写入唯一 `.part`，实时显示状态、进度、字节数、百分比与网速；支持取消、重试、缓存复核与篡改禁用。正常冷启动在授权后检查一次，不弹窗、不自动下载。
- **工作台、主题与提示**：文件/编辑/视图/设备/仿真/转到/帮助菜单、命令搜索、窗口布局与真实运行保护；新增 8 套主题（内置共 14 套）、可搜索分组缩略图选择器、显式全窗试色与固定揭色；共享时间轴位于数据页下方、输出/收起条上方；顶栏按 520–1366 实测矩形分配，英文省略号按钮 28×28；不透明高对比自绘气泡提示。
- 协议 1.0、记录格式、固件更新状态机与固件/组件信任范围未变；没有新固件。1.3.1 是首个包含新关闭协议的公开版本；从运行中的 1.3.0 或更早版本升级时，请先保存采集/录制并手动退出后运行安装器。1.3.0 及更早发布资产保持可用。

## 软件更新与迁移

- 1.2.2 及后续版本已包含常驻软件更新入口、内置生产软件公钥（`arrayreader-software-prod-2026`，指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）与官方 Stable 源。`distribution/software/stable.json` 的已签名 Stable 清单是在线更新提供项的权威列表；当前为 1.3.0（序号 2，签发 2026-12-28，到期 2027-06-26）。1.3.1 可从上方手动下载；1.3.1 的清单由维护者另行签名并发布。
- 从底栏状态入口、Ctrl+Shift+P 或窗口/菜单入口打开“软件更新…”；勾选“允许联网检查更新”（默认不联网），选择“恢复官方源”并点“立即检查”。正常冷启动在授权后会检查一次，不弹窗、不自动下载。
- 用户点击“下载并核验”后，HTTPS 响应流式下载并显示进度，支持取消/重试与缓存/篡改检查；应用不会自动运行安装器或安装。请使用安装器或便携 ZIP 升级；1.3.0 及更早用户应先保存并手动退出再运行 Setup。Beta 未开通。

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
| 上位机软件 | 更新中心支持本地文件或 HTTPS 的签名目录、Stable（默认）与自愿开启的 Beta、语义版本/平台/协议检查、用户显式下载且不自动安装。已配置官方 Stable 源与软件专用生产公钥，并已发布已签名的 Stable 清单；1.3.1 可手动下载，其清单另行签名发布。默认不联网，检查与下载须显式授权。Beta 未开通。 |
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
