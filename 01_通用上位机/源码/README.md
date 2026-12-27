# ArrayReader 1.1.0 · 源码与复现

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
安装向导（本轮不运行）：`installer\build_installer.ps1 -Version <v> -InputDir <同候选> -OutputDir <输出目录> -Iscc <ISCC.exe>`。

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
- 正式信任库为空；测试密钥/测试信任只在证据区的 test_source 中，不会进生产信任或 ZIP。


## 双语01 / Bilingual UI

- 语言：简体中文 / English；欢迎页按钮、Ctrl+Shift+P（搜索 Language 或 语言）的“设置 · 语言 / Language”均可切换。
- 词表：arrayreader/i18n_data/{zh-CN,en-US}.json（稳定 msg.<hash> 消息 ID，命名占位符）；服务 arrayreader/i18n.py。
- 偏好：settings.ini 的 ui/language；`python -B main.py --lang zh-CN|en-US` 只影响本次进程。
- 帮助：10_用户手册/en-US/<id>.md；帮助索引.json 每项含 i18n.zh-CN / i18n.en-US（旧字段保留）。
- 安装器源码：installer/ArrayReader.iss（Inno Setup 6）；本轮只做静态检查，未生成安装包。
- 自测：tests/test_bilingual01_host.py、test_bilingual01_state.py、test_bilingual01_soak.py、test_bilingual01_geometry.py。
