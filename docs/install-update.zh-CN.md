# 安装、更新与恢复说明

[English](install-update.md) · 简体中文

> 当前发布：**ArrayReader 1.3.3**（Windows x64，2026-12-31）。安装器与便携 ZIP 在 GitHub Releases 上。源码/离线检查与包自检通过；安装器未在干净机器实际安装，候选包实机验收仍待完成，真实硬件未验证，双语注释审计是已记录缺口。旧 1.3.2 发布及附件保持不变。已签名 Stable 清单现已登记 1.3.3（序号 5，签发 2026-12-31T08:59:07Z，到期 2027-06-29T08:59:07Z）。

## 下载与安装

- **安装器（推荐）：**[ArrayReader-1.3.3-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.3/ArrayReader-1.3.3-win-x64-setup.exe)，54,783,162 字节，SHA-256 `317c932d859a2047d1150439af30614b675e03d2dfcf35afbb12a429f482e25f`。Inno Setup 6.7.3 向导提供简体中文 / English，按用户安装。
- **便携 ZIP：**[ArrayReader-1.3.3-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.3/ArrayReader-1.3.3-win-x64.zip)，78,042,404 字节，SHA-256 `a3c5796043430db5a03f54e2e56318e52d778be9becce044aff05f5b51b9a2de`。请完整解压 `ArrayReader-1.3.3-win-x64` 文件夹，保持 `_internal` 与 `ArrayReader.exe` 同级。
- **包内 `ArrayReader.exe`（ZIP 内）：**8,955,448 字节，SHA-256 `607ea5badb296581bc97c8409cb283d7ba737078e83b05c5c3b593338b41297f`。本发布只有安装器与便携 ZIP 两个附件；校验值如上。
- **全部发布：**[github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases)。1.3.3 取代 1.3.2；旧 1.3.2、1.3.1、1.3.0、1.2.2、1.2.1、1.2.0、1.1.0 与 1.0.0 ZIP 作为历史版本仍可查阅。

这些包没有代码签名，Windows 可能显示 SmartScreen 提示。运行前核对 SHA-256（PowerShell：`Get-FileHash .\ArrayReader-1.3.3-win-x64-setup.exe -Algorithm SHA256`）。安装器已编译，但实际安装、升级、卸载尚未验证，候选包实机验收仍待完成；便携 ZIP 可作为替代。

## 1.3.3 的变更

- **修复升级准备阶段 `Out Of Range`**：Restart Manager `QueryTargetProcesses` 在空目标时不再执行 `Needed - 1` 触发无符号下溢；PID 按实际填充的 `Have` 写入，索引改为有符号整数，空目标直接返回空列表、不进入循环。
- **有界重试与数据不一致阻断**：仅在 `ERROR_MORE_DATA` 时按需扩容，最多重试 8 次；`Needed=0`、`Needed>4096`、`Have>容量` 或记录不足均按数据不一致（错误码 13）在复制文件前阻断；重试耗尽返回 234。
- **会话所有权与安全清理**：`EndRmSession` 先清空句柄再结束会话；空结果、失败、异常、不一致与重试耗尽时由查询函数结束会话，仅非空成功保留句柄供确认后的旧版 `RmShutdown` 使用；查询失败绝不当作空闲。
- **异常不吞错**：查询异常返回错误码 12200，并转为双语阻断提示（`CloseCheckException` / `CloseCheckInconsistent` / `CloseCheckUnavailable`）；`PrepareToInstall` 为初始查询与关闭协议增加保护，交互模式可重试或取消，静默模式直接阻断。仍不强制杀进程、不跳过检查、不启用退出自动安装。
- **版本与兼容性**：应用版本、构建元数据、手册与更新日志升至 1.3.3（构建日期 2026-12-31）；协议 1.0、记录格式、固件更新状态机、固件/组件信任范围与既有更新偏好未变；没有新固件。1.3.3 未代码签名。双语注释审计未完全通过（2,747 个文档字符串中 2,743 个、3,687 个注释块中 2,362 个；为工作台 01 的既有缺口）。已签名 Stable 清单现已登记 1.3.3（序号 5，签发 2026-12-31T08:59:07Z，到期 2027-06-29T08:59:07Z）；1.3.3 在线更新已开通。

## 软件更新与迁移

- 1.2.2 及后续版本已包含常驻软件更新入口、内置生产软件公钥（`arrayreader-software-prod-2026`，指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）与官方 Stable 源。`distribution/software/stable.json` 的已签名 Stable 清单是在线更新提供项的权威列表；它现已登记 1.3.3（序号 5，签发 2026-12-31T08:59:07Z，到期 2027-06-29T08:59:07Z）。已安装的 1.3.1/1.3.2 可使用官方清单；针对声明 1.3.2 目标的正式预检 72/72 项全部通过（含安装版与便携版），但未实际执行已安装客户端的提示/下载。
- 从底栏状态入口、Ctrl+Shift+P 或窗口/菜单入口打开“软件更新…”；勾选“允许联网检查更新”（默认不联网），选择“恢复官方源”并点“立即检查”。正常冷启动在授权后会检查一次，不弹窗、不自动下载。只有在选择第 3 档、源与信任可用且应用空闲时才会后台下载。
- 用户点击“下载并核验”后，HTTPS 响应流式下载并显示进度，支持取消/重试与缓存/篡改检查；应用不会自动运行安装器或安装。选择第 3 档时，已校验的后台下载会显示非模态的“安装 / 稍后 / 打开位置”底栏；点“安装”仍进入既有确认。请使用安装器或便携 ZIP 升级；1.3.2 及更早用户应先保存并手动退出再运行 Setup。第 4 档（退出时安装）保持禁用；Beta 未开通。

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
| 上位机软件 | 更新中心支持本地文件或 HTTPS 的签名目录、Stable（默认）与自愿开启的 Beta、语义版本/平台/协议检查以及用户控制的下载/安装。已配置官方 Stable 源与生产公钥；已签名 Stable 清单现已登记 1.3.3（序号 5，签发 2026-12-31T08:59:07Z，到期 2027-06-29T08:59:07Z）。1.3.3 在线更新已开通；未实际执行已安装客户端的提示/下载。第 3 档可在空闲时后台下载并显示非模态底栏；第 4 档（退出时安装）禁用。默认不联网，检查与下载须显式授权。Beta 未开通。 |
| 板卡支持包 | L1 V1-mini 与 SIM 资源内置并可离线使用。可从离线 `.arboard` 或签名目录导入；校验签名、摘要、主机/协议/固件范围、板型身份与撤回。采集中锁定当前版本，暂存版本需显式确认。生产板卡目录未配置；外部包不等于新增正式实板验证。 |
| 固件（L1 V1-mini） | `hardware_writes=false`、`update_capability: none_declared`，不支持真实写入或烧写。既有固件中心目录校验保留，但生产信任库为空。 |

- 上位机绝不会自动安装或退出；后台下载只在选择第 3 档、已授权且应用空闲时进行。1.2.2 及后续版本已内置软件专用生产公钥并发布已签名 Stable 清单 `distribution/software/stable.json`；固件/组件生产信任仍独立且为空。不要把 GitHub 令牌或其他凭据嵌入客户端。
- 仍可在“软件更新”中选择自定义本地文件或 HTTPS 目录，但必须是受信任的签名目录。官方 Stable 源已预配置；Beta 未开通。签名私钥由维护者离线保管，绝不进入客户端或仓库。
- 升级上位机时，从 GitHub Releases 下载新的安装器或 ZIP，并保留录制文件和 `settings.ini`。软件回退到旧版需要手动保留上一份完整 onedir 目录。扩展中心支持回退板卡支持包和恢复内置版本。

## 回退与恢复

- 上位机软件：关闭程序，保留录制文件和 `settings.ini`，回到上一份完整的 onedir 目录或源码快照。没有已验证的自动回滚或安装器回退路径；软件更新中心不会替换正在运行的安装。
- 板卡支持包：在扩展中心选择先前已验证且兼容的版本，或选择“恢复内置”。暂存版本须在采集/记录/回放结束后由用户显式确认。不会更改真实硬件写入。
- 固件：L1 V1-mini 没有受支持的软件更新或烧写路径。维护者做任何有线恢复前必须先核对板型标识和硬件修订版。不要强刷裸 BIN/HEX，不要改 BOOT 选项，也不要写入其他板型的镜像。
- 若出现任何异常（意外文件、版本或板型不对、检查失败、写入中断），立即停止；不要继续烧写，也不要将设备用于测量。保留证据并联系维护者。
