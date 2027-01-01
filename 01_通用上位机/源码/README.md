# ArrayReader 1.3.4 · 源码与复现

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


## UI优化01/02/03 与 1.3.0 打包（历史记录）

- 1.3.0 在 1.2.2 基础上纳入 UI优化01/02/03 与小窗修整：VS Code 式圆角工作台页签与稳定视图、圆角活动栏/侧栏两态、多板“停止全部”快照与取消、按真实矩形分配的 520–1366 双语顶栏、英文仪器用语与方向短标签、520×360 演示热图底部坏点/矩阵说明按高度重排，以及改版后的双语安装向导（品牌侧图/页头小图、新装欢迎页、可返回目录页、选项/完成页自适应）。
- 本机打包产物位于 `09_发布/上位机/1.3.0`（便携目录、ZIP、安装器、运行说明、发布说明与 SHA256SUMS），打包与回归证据位于 `08_验证/待复验/发布1.3.0/host`；后续签名与公开发布记录见 `08_验证/待复验/发布1.3.0/github/发布记录.md`。未覆盖 1.2.2 及更早的发布目录；未执行真实安装/升级/卸载。

## 1.3.4 已发布（A_返修02/03/04；Stable sequence 6 已上线）

- **在已发布 1.3.3 基础上纳入更新与交互修正01（A 及 A_返修02/03/04）**：并发交接/重复退出保护、启动器就绪异步确认与非阻塞复用/准备提示、取消一致性（独立取消信号 + 启动器确认）与迟到安装防护，以及状态栏任务项、非模态详情与侧栏四格修正。已发布 1.3.3（sequence 5）的安装器/便携包/源码资产保持未改；Stable 目录随后由已签 1.3.4（sequence 6）替代。
- **1.3.4 已随 `host-v1.3.4` 公开发布**：本地产物位于 `09_发布/上位机/1.3.4`（便携目录、ZIP、安装器、运行说明、发布说明与 SHA256SUMS）；打包、自检、回归与发布物核对证据位于 `08_验证/待复验/发布1.3.4_取消一致性/host`；公开发布记录见 `08_验证/待复验/发布1.3.4_取消一致性/github/发布记录.md`。1.3.4 未代码签名；已签 Stable 清单随后切换为 1.3.4（sequence 6，SHA-256 `9baf9a74fd2fc677e5379630aad70e5c6a6436f351f34047cdd050ad1eca8f74`）。
- **已签名 Stable 清单**：`08_验证/待复验/发布1.3.4_取消一致性/signing/stable.json`（2,621 字节，SHA-256 `9baf9a74fd2fc677e5379630aad70e5c6a6436f351f34047cdd050ad1eca8f74`；version 1.3.4、stable、sequence 6、production；上一份为已签 1.3.3 sequence 5）。生产公钥验签、匿名 raw 读回与正式预检 72/72 通过；已按原字节写入 `distribution/software/stable.json` 并提交（`837a81458e8afbda876c13567e4f638934081192`），1.3.4 在线更新已开通。
- 功能修复与验证边界见 `08_验证/待复验/更新与交互修正01/A_返修04/README.md` 及 A_返修02/03 材料；真实安装器/真实安装升级/实板未测项见 A_返修04 的 `未测项.md`。

## 1.3.3 已公开发布 · 安装器越界01 修复（历史）

- **1.3.2 已公开发布（历史 sequence 4）**：1.3.2 本机产物在 `09_发布/上位机/1.3.2`，打包与验收复跑证据在 `08_验证/待复验/发布1.3.2_主验收复修01/host`。1.3.2 及更早发布物保留、不覆盖。1.3.1（`host-v1.3.1`，sequence 3）为上一已发布版本，历史证据见 `08_验证/待复验/发布1.3.1`。
- **1.3.3 在已发布 1.3.2 基础上纳入安装器越界01 修复**：修复升级准备阶段 `QueryTargetProcesses` 在空目标时因 UINT 下溢触发 `Out Of Range`；按实际填充 `Have` 写入 PID、有符号索引、有界 `ERROR_MORE_DATA` 重试、会话统一清理与异常阻断提示（`CloseCheckException`/`CloseCheckInconsistent`/`CloseCheckUnavailable`）；原有精确目标、关闭协议、交互确认、语言与更新偏好逻辑保持。证据见 `08_验证/待复验/安装器越界01/host`。
- **1.3.3 已公开发布**：安装器与便携 ZIP 已随 `host-v1.3.3` 发布，并已登记并上线为已签 Stable sequence 5；本机产物位于 `09_发布/上位机/1.3.3`（便携目录、ZIP、安装器、运行说明、发布说明与 SHA256SUMS），打包、自检、回归与发布物核对证据位于 `08_验证/待复验/发布1.3.3_安装器越界01/host`，公开发布记录见 `08_验证/待复验/发布1.3.3_安装器越界01/github/发布记录.md`。1.3.2 及更早发布目录保留、不覆盖。
- 1.3.3 回归与静态检查见 `08_验证/待复验/安装器越界01/host/结果汇总.json`；本轮重新打包、自检、发布物核对与待签目录结果见 `08_验证/待复验/发布1.3.3_安装器越界01/host/结果汇总.json`；1.3.2 工作台01 主验收复修历史见 `08_验证/待复验/工作台交互与传感器库01/主验收01/复修01/结果汇总.json`；旧实例/退出保护/更新界面专项证据见 `08_验证/待复验/1.3.0实测反馈01` 与 `复修02`。
- 验证入口：安装器越界01 新增 8 项 + 安装器相关 9 套件 58/58（含静态检查 83/83、完整 `.iss` 隔离 ISCC 语法编译与真实 Inno/Restart Manager 查询探针）；工作台/旧回归历史见 `复修01` 与 1.3.2 证据目录；打包后源码/stage/解压 EXE 中英自检各 10/10。

## 软件更新入口（软件更新入口01/02/03 · 1.2.2 打包批次）

- 常驻入口：底栏最左侧始终可见可点击的软件更新短状态（无源/未允许联网/未配置软件签名公钥/未检查/最新/发现新版/检查失败等真实状态）；命令面板（Ctrl+Shift+P）的“软件更新…”与首选项（Ctrl+,）/主题类对话框中的同名按钮都进入同一个单例 `_open_software_updates` 对话框。
- 默认 Stable、联网关闭。官方源按通道配置在 `resources/software/sources.json`：只有 `launched=true` 的条目才是活动源；当前 Stable 已配置正式 GitHub Raw 地址并标记 `launched=true`，Beta 未开通（不请求、不回退 Stable）；支持“恢复官方源”，保留已有自定义源和显式授权状态。勾选联网授权后才会请求官方源；正式目录/附件尚未发布或不可读时检查会失败，不显示“已是最新”。手工填写的本地/HTTPS 源必须通过软件专用签名校验。1.2.2、1.3.0、1.3.1、1.3.2、1.3.3 与 1.3.4 已公开发布；1.3.4 已随 `host-v1.3.4` 发布安装器与便携 ZIP（未代码签名），当前源码版本为 1.3.4；已签 Stable 目录已切换为 1.3.4（sequence 6，目录 SHA-256 `9baf9a74fd2fc677e5379630aad70e5c6a6436f351f34047cdd050ad1eca8f74`，签发 2027-01-01T04:03:12Z，到期 2027-06-30T04:03:12Z），1.3.4 在线更新已开通；`发布1.3.1/signing/`、`发布1.3.2_主验收复修01/signing/` 与 `发布1.3.3_安装器越界01/signing/` 为已签并已上线的历史归档，不应再用于后续上线。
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

## UI优化01 · VS Code 式工作台页签（A1，源码阶段）

- 新模块 `arrayreader/ui/workspace.py`：稳定视图 ID 的 `WorkspaceModel` 与自绘 `WorkspaceTabs`（单行、自适应宽度、32–36 逻辑像素栏高、16 图标、20×20 关闭热区、活动/悬停关闭符号、固定图标、落点线、横向滚动、右端全部打开项菜单、键盘焦点与无障碍描述）。
- 统一导航：活动栏、命令面板、欢迎页、热图摘要帮助、状态栏温度/软件更新入口、检查器跳转与程序内部跳转均经 `MainWindow._set_page`；首次激活打开页签，重复激活只聚焦。切换页签不切板、不重启采集或重发命令。
- 交互：拖动重排并显示落点线；中键关闭普通页；右键所点页菜单（关闭当前目标/其他/右侧、固定/取消固定、重新打开已关闭）；固定项集中在左侧且批量关闭跳过；关闭回退最近使用，关闭最后一个进入可恢复空工作区；顶栏目标与停止入口保留。
- 快捷键：Ctrl+Tab / Ctrl+Shift+Tab 最近使用循环；Ctrl+PageUp / Ctrl+PageDown 显示顺序循环；Ctrl+W 关闭当前普通页（固定项或可编辑文本框聚焦时不关闭）；Ctrl+Shift+T 恢复最近关闭；页签聚焦时 ←/→/Home/End、Shift+F10/菜单键。保留 Ctrl+Shift+P、Ctrl+K Ctrl+T、Ctrl+B、Ctrl+J、F1、Ctrl+,（首选项，内含颜色主题入口）。
- 视图状态：全局选板，热图/趋势每类一个实例；按设备内部 key 保存/恢复选点、矩阵缩放（Ctrl+滚轮，双击复位）与色标（对数/线性、范围锁定及上下限）。回放/演示保留各自来源。
- 工作台与屏幕适配：检查器可纵向滚动并在小屏默认收起（摘要行“详情”展开）；输出折叠条保留未读数与恢复入口；状态栏左右分组并优先目标/来源/状态（含数据年龄）/录制/更新；小高度活动栏收进“更多视图”；紧凑顶栏来源徽标/搜索/版本使用短文案，目标与停止始终可见。
- 测试与证据：`tests/test_ui01_workspace.py`（9 组真实鼠标/键盘/双板/主题语言/关闭恢复用例）；`08_验证/待复验/UI优化01/host`（交付.md、结果汇总.json、原尺寸截图、几何矩阵、性能对比与日志）。本轮未打包、未安装、未上传 GitHub，应用版本保持 1.2.2。

## UI优化01 A2 · 安装向导与逐页预览（源码阶段）

- `installer/ArrayReader.iss`：`WizardStyle=modern` 浅色；`WizardImageFile`/`WizardSmallImageFile` 七档 DPI PNG（`installer/brand/`，由 `installer/tools/make_wizard_art.py` 从 `assets/brand/smillogo.png` 生成，无文字烘焙、相对路径、不进候选/便携包）。
- 页面顺序保持语言对话框→Welcome→位置→选项→准备→安装→完成；升级/修复由 `ShouldSkipPage(wpWelcome)` 跳过欢迎页。`[Messages]`/`[CustomMessages]` 更新中英短文案；`LanguageAppNote` 在 Options 动态说明中实际展示；任务列表下方用原生 `TNewStaticText` + `WizardForm.AdjustLabelHeight` 显示新装/升级提示；进入非升级目录的选项页执行 `WizardSelectTasks('!changelanguage')` 清除残留勾选；`UpdateReadyMemo` 只显示目标版本/模式/最终目录/快捷方式/语言处理；完成页按 `FrozenUpgrade` 选择全新安装或更新/修复措辞。
- 升级/安装/写语言/静默/取消既有语义保持：复制前 `ssInstall` 冻结；新装写 `install_language.txt`，升级仅显式改语言写 `language_override.txt`，写失败提示区分新装/升级；桌面快捷方式始终默认不勾选（不继承）；不授予联网许可；不改主题/工作区/记录；`install_form.json` 仅安装版部署。
- 工具链与来源：本地 Inno Setup 6.7.3（whatsnew 记录；ISCC PE VersionInfo 0.0.0.0），最低语法基线 6.5.2；中文用项目内 `installer/ChineseSimplified.isl`（官方 issrc is-6_7_3 Unofficial 翻译，6.5.0+ 消息；本机编译器 Languages 无简体中文），English 用 `compiler:Default.isl`；`installer/languages.json` 与 README 已同步修正。
- 测试/证据：`tools/check_installer_source.py` 42 项静态检查；`tests/test_ui01_installer_state.py`（4 组状态模型：新装/升级保留/改语言/目录往返/取消/静默/路径异常/写入失败）；`tests/test_ui01_installer_source.py`（4 组资源/生成器/双语消息/README 复核）；既有 `test_bilingual02_rework.py`（23/23）与 `test_feedback01_ui_sim.py`（3/3）通过。离线双语逐页预览（明确“设计预览，未运行安装器”）位于 `08_验证/待复验/UI优化01/installer/逐页设计预览.html`。
- 边界：本轮未运行 ISCC、未编译/签名安装包、未安装/升级/卸载；原生向导截图、各 DPI、高对比、静默/取消等实机项全部待后续打包实测（见证据 `未测项.md`）。给 C 的来源清单注意事项：`installer/brand/`、生成器、`ChineseSimplified.isl`、`.iss` 一起纳入源码发布清单，且永不复制进候选/便携 ZIP。

## UI优化02 · 圆角工作台、活动栏与多板停止全部（A1，源码阶段）

- 活动栏：修复 `railButton` QSS `min-height:0` 覆盖，按钮/溢出/绘制共用几何常量（栏宽 46、命中区 44×43、间隔 1/中心距 44、图标 23、32×32 圆角 4 局部悬停底、强调色图标+细竖线选中）；按使用频率视觉排序（热图、趋势、记录、健康、标定、开始、扩展、诊断、固件、帮助），设置固定靠底；低高度收进“更多视图”并优先保留当前视图，最下项与设置不相撞。
- 圆角工作台：窗口背景在区域间露出约 4px；侧栏收起时活动栏独立圆角窄条、中央卡片左移并在页签栏左侧出现“设备”鼠标恢复按钮；展开时活动栏与设备树合并外圆角（共享直边），右侧留 4px 窄缝与圆角中央卡片；外半径 8。消除方形子控件盖圆角：页面/堆栈透明、卡片自绘/承载背景、日志内缩。
- 页签轮廓：`workspace.py` 用抗锯齿 QPainterPath 自绘活动页上角约 7、左右下角约 5 反向圆弧并无缝接入内容底色；普通主题移除通栏强调顶线，高对比主题保留边界线；首项贴左共边，保留关闭/固定槽位、落点线、滚动裁切、焦点、溢出菜单。顶部搜索框加宽并按可用空间伸缩、圆角 6；通用按钮/输入框/菜单轻圆角。欢迎页改为真实左右两组内容：开始/打开记录/连接/模拟/示例与真实最近记录。
- 行为：顶栏在“停止当前板”旁新增独立“停止全部”菜单（打开先列目标与数量），用既有引擎逐板停止并报告已请求/失败/未确认；不操作未运行板、不调用独立录制停止、不向回放发命令。Ctrl+Tab/Ctrl+Shift+Tab 改为本次按住 Ctrl 为一个循环，松开 Ctrl 或失焦立即结束；完整快捷键先在最近两页往返，按住多次 Tab 遍历多页，保留反向与输入框 Ctrl+W 保护。
- 测试/证据：新增 `tests/test_ui02_rework.py`（4 组：六主题×中英×两尺寸实际几何、圆角区域/页签路径与恢复入口、多板停止全部双板/单板/部分失败/回放/小屏、Ctrl+Tab 语义）；`08_验证/待复验/UI优化02/host` 含 11 张原生实测截图、96 行四倍率六主题几何 JSON、结果汇总与日志；另保留 UI优化01 回归。原生 100/125/150% 桌面混合 DPI 与真实物理键盘仍属未测（offscreen 倍率扫描不等同原生多屏）。本轮未打包、未安装、未改真实设置、未上传 GitHub，版本保持 1.2.2。

## UI优化02 A2 · 安装向导返工（源码阶段）

- `installer/ArrayReader.iss`：显式 `DisableWelcomePage=no`（新装保留欢迎页，升级仍由 `ShouldSkipPage(wpWelcome)` + `IsUpgrade` 跳过）与 `DisableDirPage=no`（升级可返回安装位置页并沿用已有目录预填）。
- 选项页：移除新建说明控件，复用原生顶部 `WizardForm.SelectTasksLabel`（`OptionsNote` 为别名）；保存原生基准，进入页面时用 `AdjustLabelHeight` 测量并从基准重算 `TasksList.Top/Height`，检查不重叠、最小高度 `ScaleY(48)` 与父页面 `ClientHeight`，极端字体回退原生短提示，避免累计缩短。
- 完成页：只在正常完成（原生 `YesRadio/NoRadio` 不可见）覆盖正文；重启/错误/取消保持原生。未勾选桌面快捷方式只用 `FinishedFreshBodyStart`（仅开始菜单）；勾选才提桌面快捷方式。`RunList` 随正文高度移动并保持底部锚定，空间不足回退原正文与旧位置；标题沿用原生。
- 状态模型/预览/断言同步：`installer/installer_state_model.py` 新增显式页面与选项/完成页边界模型；`tools/check_installer_source.py` 48 项；新增 `tests/test_ui02_installer_state.py`（3/3）与 `tests/test_ui02_installer_source.py`（3/3），保留 UI优化01 的 4/4+4/4。离线设计预览（6 场景/26 卡片，明确标注“设计预览，未运行安装器”）与说明位于 `08_验证/待复验/UI优化02/installer`。本轮未运行 ISCC、未编译/安装/升级/卸载，原生向导全部待后续打包实测。

## UI优化03 · 停止全部快照与双语顶栏局部返工（源码阶段）

- `mainwindow.py`：`_stop_all_snapshot()` 在菜单打开/动作触发前按稳定设备键 + 采集会话或本次启动身份生成快照；菜单和批量动作共用同一份清单，并在执行前完整重新核对。出现新接入、等数量换板、同板重连/新会话、目标失联或只报告状态变化时**取消本次停止**，记录前后公开清单与日志/按钮提示并刷新目标，不对新目标补发 STOP。动作仅停止快照内仍匹配的活跃板卡并逐板报告请求/失败/未确认；停止中/未确认只报告且不计入可停止数量，仅未确认时按钮禁用、不提供批量动作；单板停止保持独立，不结束独立录制、不向回放/空闲板发命令。
- 顶栏：新增按实际布局完成后的控件矩形/所需文本宽度/相交与越界检查的 `_fit_top_bar`，搜索从完整（含快捷键）缩为短文案，主题、帮助、记录依次收进 `More`（更多）菜单，仍不足时搜索退为纯图标并把开始（品牌）也收进 `More`；宽 520–1366 都保留来源徽标、目标尾号（`cur_label` 与停止按钮）和停止当前板，侧栏收起时固件状态保留版本短入口和完整提示；来源徽标在右侧与目标/停止/录制/主题/帮助同组。
- 英文用语：`Order`→`Commands`；FWD/REV 统一为 `Drive rows, sense columns` / `Drive columns, sense rows`；固定方向与双向禁用提示改为简明仪器用语；侧栏方向控件使用 `Row TX / Col RX` / `Col TX / Row RX` 短标签并提供完整方向提示，翻译键/协议值/测量语义未改。
- 回归/证据：新增 `tests/test_ui03_rework.py`（5 组：新板加入取消后正常两板、等数量换板/同板新会话/目标失联、部分失败/单板停止/仅未确认、12 宽度×中英×侧栏开关×单/双板顶栏实测、英文方向/命令用语）；`08_验证/待复验/UI优化03/host` 含改前/改后探针清单与截图、真实 STOP 命令计数、四倍率 384 行顶栏扫描与 UI01/UI02 回归。未打包、未安装、未改安装器/硬件/协议/版本/历史证据/真实设置；原生多 DPI 显示与物理键鼠仍待实机。
- 小窗补充（附加修整）：演示/记录回放期间后台采集的停止按钮在实测放不下完整 `Background acquisition` / `后台采集` 时缩为 `Stop #9191 (BG)` / `停止 #9191（后台）`，保留 Stop、完整目标尾号和明确后台标识，提示与无障碍名仍为完整后台采集含义；只改文案，点击仍只停止当前板且不退出回放。热图在矮窗口（520×360，含日志展开）按实际可用高度把坏点数量放入底部独立页脚标签，把矩阵尺寸/方向/来源说明移入“详情”与提示，色标、单位和上下界保持可见且控件行不压热图；520×480 等常规高度保留色标下坏点行并为其预留独立底带。回归见 `tests/test_ui03_small_window.py`，交付目录 `08_验证/待复验/UI优化03/small_host`。
