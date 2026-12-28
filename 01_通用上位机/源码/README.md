# ArrayReader 1.2.2 · 源码与复现

English: [README.en.md](README.en.md)

这是通用 Windows 上位机 ArrayReader 的源码根目录。

## 入口

- `main.py` —— PyInstaller 入口（开发也可直接运行：python -B main.py）。参数：--version、--self-check、--trace <out>、--interop <trace.jsonl> [--out report.json]、--screenshots <dir>、--demo <file>、--open-record <dir>。
- `arrayreader/` —— 核心包：protocol、r16、semver、simulator、engine、recorder、calibration、firmware、firmware_service、updater、demo、trace、interop、selfcheck、shots、ui/。
- `tests/` —— r04_evidence.py（34 条验收自测）、make_trace_and_interop.py、test_firmware_service.py。
- `build.ps1` / `ArrayReader.spec` / `requirements.lock.txt` / `version_info.txt` / `assets/` —— 打包与许可。
- `../主题`、`../UI参考` 等为平台只读资料；本程序不修改共享协议和板卡文件。

## 依赖（锁定）

Windows x64；CPython 3.13.15。见 requirements.lock.txt：PySide6 6.12.0、numpy 2.5.3、pyserial 3.5、
cryptography 51.0.1、openpyxl 3.1.5、Pillow 12.3.0、pyinstaller 6.22.3、pyinstaller-hooks-contrib 2026.8。
安装：python -m pip install -r requirements.lock.txt

## 构建（双语02 起参数化）

    cd 01_通用上位机\源码
    .\build.ps1 -Version <version> -InputDir <已构建 onedir 候选> -OutputDir <输出目录>

三个参数都必填，没有默认版本或旧发布目录回退。脚本先调用 `tools\validate_build_input.py` 校验 EXE、
双语词表、六主题和双语帮助；缺失或旧 1.0.0 候选会立即拒绝，不写输出。build.ps1 不再自行运行 PyInstaller，
InputDir 应来自另行锁定工具链构建的 onedir 候选（含 ArrayReader.exe 与 _internal）。
安装向导（另行运行）：`installer\build_installer.ps1 -Version <v> -InputDir <同候选> -OutputDir <输出目录> -Iscc <ISCC.exe>`。

## 自检

    python -B main.py --self-check --report <可选json路径>
    dist\ArrayReader\ArrayReader.exe --self-check
    dist\ArrayReader\ArrayReader.exe --version-out <文本文件>

自检只使用内置虚拟板，不枚举或打开任何串口；通过返回 0，并写 UTF-8 JSON 到
AppLocalDataLocation\ArrayLab\ArrayReader\selfcheck_report.json（或 --report / ARRAYREADER_SELFCHECK_REPORT）。

## 核心约束

- 真实串口：必须由用户在“连接设备…”手动选择后才打开；不会自动探测所有 COM，也不会改 BOOT/NRST/RTS/DTR。
- 只有成功 START ACK 且收到 DATA 才进入采集中。500 ms PING 心跳；2 s 无帧转数据流中断，不自动续采。
- 温度 GET_TEMP 1 Hz、100 ms 超时、不重试；STOP/PING 优先；L1 只显示 MCU 结温 + 传感器温度 未配备。
- 双向 START_DIR 与 TLV 0x10–0x13 仅对模拟 model 0xFF01 启用；真实串口拒发。
- 真实固件写入对 L1 关闭（只查看与下载）；模拟更新器只写本地 ledger，不开串口。
- 固件正式信任库仍为空；软件专用生产信任已内置维护者公钥。测试密钥/测试信任只在证据区/test_source 中，不会进生产信任或 ZIP。


## 软件更新入口（软件更新入口01/02/03 · 1.2.2 打包批次）

- 常驻入口：底栏最左侧始终可见可点击的软件更新短状态（无源/未允许联网/未配置软件签名公钥/未检查/最新/发现新版/检查失败等真实状态）；命令面板（Ctrl+Shift+P）的“软件更新…”与设置/主题类对话框（Ctrl+,）底部的同名按钮都进入同一个单例 `_open_software_updates` 对话框。
- 默认 Stable、联网关闭。官方源按通道配置在 `resources/software/sources.json`：只有 `launched=true` 的条目才是活动源；当前 Stable 已配置正式 GitHub Raw 地址并标记 `launched=true`，Beta 未开通（不请求、不回退 Stable）；支持“恢复官方源”，保留已有自定义源和显式授权状态。勾选联网授权后才会请求官方源；正式目录/附件尚未发布或不可读时检查会失败，不显示“已是最新”。手工填写的本地/HTTPS 源必须通过软件专用签名校验。当前源码版本为 1.2.2，已用于本机打包候选；是否已上传/发布以发布记录为准。
- 软件更新使用独立公钥资源 `resources/software/trust/software_production_trust.json`（源码与冻结 `resources/software/...` 布局一致，见 `resources.py` 与 `ArrayReader.spec`）；当前已内置 1 把维护者软件生产公钥（key ID `arrayreader-software-prod-2026`，指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）。固件 `11_固件分发/trust/production_trust.json` 与组件信任范围保持不变，软件用途信任不能加载为固件/组件信任；正式在线更新仍取决于已签目录与附件实际发布。
- 安装形态：`installer/install_form.json` 仅由 Inno Setup 写入安装目录；`software_update.detect_install_form()` 用该标记及旧版卸载注册表位置区分 installer/portable/source，`evaluate()` 据此选择 setup.exe 或 ZIP。规则见 `tools/validate_build_input.py` 与 `installer/ArrayReader.iss` 静态检查。
- 离线维护者工具：`12_软件更新分发`（加密 Ed25519 密钥、公钥指纹、待签/签名、独立验签、续签、换钥合并、到期预警与上线预检），不在客户端安装包内。
- 返修02：`software_updates/source_mode` 显式持久化，区分无 `source` 键、显式空自定义源和已有自定义地址；仅勾选/切通道/首条状态不丢官方模式，跨重启不注入授权或模式。签名有效但已过期的更高序号只记已见，不推进 `last_success`、不覆盖最后可用缓存、禁止推荐/下载并持久报告 `expired_catalog`；更高有效序号才恢复，低序号/同序号异内容仍拒。下载结果绑定来源/通道/授权/目标版本与资产，切换时取消并清空消息/打开按钮（不删除已下载文件），旧异步结果不能覆盖。正式预检改为读取候选自身软件信任/官方源并以候选实际公钥验签，独立核对精确资产/URL；`--mode development` 保留空配置运行但 `online_live_verified` 始终 false。
- 返修03：发布预检新增 `material_ready`、`target_applicability_ready` 与 `online_live_verified` 分层；安装版/便携版分别复用客户端 `evaluate` 与资产兼容逻辑核对声明目标旧客户端能否收到指定版本（默认 Windows x64/协议 1.0/Windows 10.0.22631，可用 `--target-version`/`--target-protocol`/`--target-os-version` 覆盖），首发同版本仍核对资产适用性，提高门槛列出基线旧端影响。更新说明/详情/警告/状态仅在文本真正变化时写入控件，保留阅读选区、焦点与滚动位置；维护者菜单 4 首次确认接受 y/yes/是，后续接受 n/no/否，回车为否，无法识别重问。
- 回归：`tests/test_software_update_entry01_{core,ui,tool}.py`、`tests/test_software_update_entry02_{core,ui,tool}.py`、`tests/test_software_update_entry03_{preflight,tool,ui}.py`；隔离证据在 `08_验证/待复验/软件更新入口01/host`、`08_验证/待复验/软件更新入口02/host` 与 `08_验证/待复验/软件更新入口03/host`。

## 双语01 / Bilingual UI

- 语言：简体中文 / English；欢迎页按钮、Ctrl+Shift+P（搜索 Language 或 语言）的“设置 · 语言 / Language”均可切换。
- 词表：arrayreader/i18n_data/{zh-CN,en-US}.json（稳定 msg.<hash> 消息 ID，命名占位符）；服务 arrayreader/i18n.py。
- 偏好：settings.ini 的 ui/language；`python -B main.py --lang zh-CN|en-US` 只影响本次进程。
- 帮助：10_用户手册/en-US/<id>.md；帮助索引.json 每项含 i18n.zh-CN / i18n.en-US（旧字段保留）。
- 安装器源码：installer/ArrayReader.iss（Inno Setup 6）；本轮只做静态检查，未生成安装包。
- 自测：tests/test_bilingual01_host.py、test_bilingual01_state.py、test_bilingual01_soak.py、test_bilingual01_geometry.py。
