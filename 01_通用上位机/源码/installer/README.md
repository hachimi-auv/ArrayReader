# ArrayReader installer source (ZH / EN) — 1.3.0 实测反馈01 · 复修01

本目录是 Inno Setup 6 的 Windows 安装向导源码、状态模型与回归测试依据。1.3.0实测反馈01 已修复 `{app}` 初始化前展开、欢迎页/升级身份、原生复选框与旧实例处理；**复修01** 按 review 提示词第 3/4 项进一步修复等待误判：新协议 `waiting`/`exiting`/`declined`、per-PID ack 优先、45 秒有界等待、8 秒后仅按目标 EXE 文件版本确认 legacy（<=1.3.0）、未知/高于 1.3.0 返回 `UNCONFIRMED` 安全中止、迟到 ack 忽略与重试清理。

Below is the Inno Setup 6 installer source with the Python lifecycle model and regression tests. Feedback-01 fixed early `{app}` expansion, welcome/upgrade identity, native checkboxes and running-instance handling. **Rework 01** fixes wait misclassification: new-protocol `waiting`/`exiting`/`declined`, per-PID ack preference, a bounded 45-second wait, legacy confirmation after 8 seconds only via the target EXE file version (<=1.3.0), `UNCONFIRMED` safe abort for unknown/newer versions, late-ack ignoring and retry cleanup. **Source and isolated tests were run; the installer was not executed and no candidate/release was produced — native install/upgrade acceptance remains pending on a candidate machine.**

**复修02**：安装器结束/中止/重试清理改为按本轮 `nonce` 限定（`CleanupCloseRound`），仅删除属于本轮的 request、共享 ack 与目标 per-PID ack，保留不同 `nonce` 的新请求/新回执；app 侧对已受理请求做轮次绑定与失效处理（见 `arrayreader/update_handoff.py`、`mainwindow.py`）。

**Rework 02**: installer end/abort/retry cleanup is now scoped to this round `nonce` (`CleanupCloseRound`), deleting only the request, shared ack and target per-PID acks belonging to this round while preserving files of a different nonce (a new request/ack); the app side binds an accepted request to its round and invalidates old confirmations (see `arrayreader/update_handoff.py` and `window`/`mainwindow.py`).

**1.3.1 正式版打包**：安装器以 `-Version 1.3.1` 由 Inno Setup 6.7.3 实际编译（证据见 `08_验证/待复验/发布1.3.1/host/installer_build/`），产物位于 `09_发布/上位机/1.3.1/installer/`；旧实例协议与 legacy 上限仍为 `1.3.0`。未执行真实安装/升级/卸载，原生向导实机项仍待候选机验收。

**1.3.1 stable packaging**: the installer was compiled with Inno Setup 6.7.3 using `-Version 1.3.1` (evidence under `08_验证/待复验/发布1.3.1/host/installer_build/`), with the artifact under `09_发布/上位机/1.3.1/installer/`; the running-instance protocol and legacy ceiling remain `1.3.0`. Real install/upgrade/uninstall was not executed and native-wizard field checks remain pending.

## 工具链与最低版本

- 本机工具链：`%LOCALAPPDATA%\Programs\Inno Setup 6`（`ISCC.exe` 报告 Compiler engine version **6.7.3**，Non-commercial use only）。
- 脚本最低语法基线 **6.5.2**：`x64compatible`（6.3.0+）、PNG `WizardImageFile`/`WizardSmallImageFile`（6.5.2+）、`WizardDirValue`、`TNewCheckBox`、`PrepareToInstall`、`WizardSilent`、`SaveStringsToUTF8FileWithoutBOM`、`LoadStringsFromFile`、`GetVersionComponents`/`PackVersionComponents`/`ComparePackedVersion` 均满足。Restart Manager（`Rstrtmgr.dll`，Vista+）通过 `external ... stdcall delayload` 调用；目标系统为 Inno 6 支持的 Windows 10/11 x64。
- Local toolchain: Inno Setup 6.7.3; minimum syntax baseline 6.5.2. Restart Manager is loaded via `external ... stdcall delayload`; target is Windows x64 supported by Inno 6.

## 语言文件来源

- 简体中文：使用 installer 目录内随源保存的 `ChineseSimplified.isl`（取自官方 `jrsoftware/issrc` 的 `is-6_7_3` `Files/Languages/Unofficial/ChineseSimplified.isl`，Unofficial 翻译，6.5.0+ 消息）；本机编译器 `Languages\` 目录没有 `ChineseSimplified.isl`，因此不能写成 `compiler:Languages\ChineseSimplified.isl`。
- English：使用编译器自带的 `compiler:Default.isl`。
- `languages.json` 的 `messages_file` 与 `.iss`/README 一致；该文件也登记了关闭协议的字段、per-PID/共享文件名、状态/原因、8s/45s/20s/6 次与版本门控，`tools/check_installer_source.py` 会核对脚本常量。
- Chinese uses the repo-local `ChineseSimplified.isl`; English uses `compiler:Default.isl`. `languages.json` also records the close-request/ack fields, per-PID/shared names, timings and version gate checked against the script constants.

## 页面顺序与升级身份（反馈01，保留）

- 页面顺序：语言选择对话框 → Welcome → Select Directory → Install Options → Ready → Installing → Finished。**Welcome 始终显示**，不再有 `ShouldSkipPage`，也不在早期回调探测 `{app}`。欢迎/安装位置文案同时适用于全新安装与更新/修复，不承诺升级时首次启动语言会改变。
- 纯判断函数 `DirectoryHasInstallation(Dir)`：拒绝空串和相对路径（只接受 `X:\...` 或 `\\server\...`），只检查 `AddBackslash(Dir) + 'ArrayReader.exe'`；不展开 `{app}`、不读 `WizardForm`、不写文件、不误查当前工作目录。
- `WizardDirValue` 只通过 `CurrentWizardDir` 读取，且必须 `WizardInitialized = True`（`InitializeWizard` 末尾设置）。`InitializeWizard` 只创建控件、记录布局和隐藏原生任务列表，不做目录探测。`CurPageChanged` 才按当前目录刷新任务页；`UpdateReadyMemo` 按当前最终目录实时判断模式；`PrepareToInstall`/`ssInstall` 通过 `ExpandConstant('{app}')` 取最终目录（此时已初始化），不再存在任何早期 `{app}` 调用。
- `[Tasks]` 不再使用 `Check:` 参数（原 `Check: IsUpgrade` 会在 `{app}` 初始化前被求值）；`[Tasks]` 仅保留任务定义供 `[Icons]` 与静默 `/TASKS=` 使用，原生 `TasksList` 被隐藏且不可聚焦，交互界面由原生独立 `TNewCheckBox` 操作并双向同步隐藏任务状态。
- **冻结**：`ssInstall` 复制文件前调用 `FreezeUpgradeState`，用 `DirectoryHasInstallation(ExpandConstant('{app}'))` 冻结 `FrozenUpgrade`；`ssPostInstall` 只读冻结值，若 `UpgradeStateFrozen` 为假则 `RaiseException`（不捕获、不继续写文件）。完成页、语言交接和摘要都使用同一最终目录/冻结语义。
- 保留：`AppId`、`PrivilegesRequired=lowest`、`{localappdata}\Programs\ArrayReader`、`UsePreviousAppDir=yes`、`UsePreviousTasks=no`（任务选择 not inherited from a previous installation）、`ShowLanguageDialog=yes`、桌面快捷方式默认不勾选、升级默认保留软件语言、显式勾选才写一次性 `language_override.txt`、`install_form.json` 只由安装器写入安装目录。
- Page order and upgrade identity are unchanged from feedback 01: Welcome always shows, `ShouldSkipPage` is removed, `{app}` expands only in `PrepareToInstall`/`FreezeUpgradeState`, `WizardDirValue` is guarded by `WizardInitialized`, and upgrade state is frozen at `ssInstall` from the final folder; `ssPostInstall` never re-probes the EXE.

## 复选框与任务页布局（反馈01，保留）

- 隐藏原生 `TasksList`（`Visible := False; TabStop := False`），在 `SelectTasksPage` 上创建两个原生独立 `TNewCheckBox`：`DesktopCheck` 与 `LanguageCheck`；只保留一套可见可操作选项。顶部说明复用原生 `WizardForm.SelectTasksLabel`，下方是分组标签 `附加快捷方式：` 与两个复选框。
- DPI/安全边距：`OptionsSafeLeft := ScaleX(4)`，`OptionsCheckWidth := ClientWidth - 2 * OptionsSafeLeft`，复选框高度 `ScaleY(17)`，说明高度用 `AdjustLabelHeight`；说明、分组标签、复选框依次排布不重叠/不越界；极端文案回退 `OptionsShortNote` 与紧凑布局（隐藏分组标签）并记录 `tasks_layout overflow=1`。
- 状态双向一致：`DesktopCheck.OnClick`/`LanguageCheck.OnClick` 调用 `WizardSelectTasks`；`RefreshTasksPage` 用 `WizardIsTaskSelected` 回填并设置 `LanguageCheck.Visible/Enabled/TabStop`；`[Icons]`、摘要、完成页、语言交接读同一隐藏任务状态。返回改目录或跨升级目录清掉改语言勾选；新装目录不显示/不生效改语言；静默 `/TASKS=` 与默认未勾选保持。
- The native `TasksList` is hidden and replaced by two native `TNewCheckBox` controls; the top note still reuses `WizardForm.SelectTasksLabel`; DPI-safe margins, two-way task sync, folder-change clearing and silent `/TASKS=` remain unchanged. Native rendering/focus/DPI screenshots remain untested.

## 旧实例处理与冻结的 request/ack 协议（复修01）

- `[Setup]` 显式 `CloseApplications=no`、`RestartApplications=no`：不使用 Inno 内置自动关闭/重启，避免静默自动关旧版、以及与 `[Run]` postinstall 重复启动。`[Run]` 仍是单条 `nowait postinstall skipifsilent`，仅由用户在完成页勾选决定启动一次。
- `PrepareToInstall` 用 Windows Restart Manager **只注册目标目录 `{app}\ArrayReader.exe`** 精确识别占用进程（`RmStartSession`/`RmRegisterResources`/`RmGetList`）；不按进程名扫描、不影响便携版或其他安装路径、不使用 `RmForceShutdown`/`TerminateProcess`/`taskkill`/关机。目标目录无 EXE 或查询无进程即直接继续。
- **协议文件**（`%LOCALAPPDATA%\ArrayLab\ArrayReader`，UTF-8 无 BOM，单行 JSON）：
  - `update_close_request.json`：`{schema:1, kind:'arrayreader.update.close', target_app_dir, pid, pids, nonce, requested_utc}`。`target_app_dir` 规范化（绝对路径、反斜杠、去末尾反斜杠、保留大小写）；`pid/pids` 列出全部目标 PID；`requested_utc` 生成一次并同时用于请求写入与 ack 时间校验。
  - `update_close_ack.<pid>.json`（per-PID）与 `update_close_ack.json`（共享镜像）：`{schema:1, kind:'arrayreader.update.close.ack', target_app_dir, pid, nonce, status:'waiting'|'exiting'|'declined', reason, acked_utc}`。app 先写 per-PID，再镜像共享；其他实例可能覆盖共享。
  - ack 状态：`waiting`/`exiting` 的 `reason` 必须为空；`declined` 必须带允许的 `reason`：`recording`、`device_busy`、`save_failed`、`user_cancelled`、`capture_active`、`firmware_busy`、`target_changed`、`timeout`。
- **严格校验**：安装器校验 `schema=1`、`kind`、`nonce`、`target_app_dir`（规范化、大小写不敏感）、`pid`（必须在目标 PID 中）、`status`、`reason`、`acked_utc`（严格 `YYYY-MM-DDTHH:MM:SSZ` UTC，且不早于本次 `requested_utc`）；错 nonce/目录/PID/非法 reason/时间倒挂/过期均拒绝。**每个目标 PID 优先读 per-PID；只有 per-PID 缺失或无效时才回退共享 ack，且共享 ack 的 `pid` 必须等于该目标 PID。**
- **等待流程**（250ms 轮询所有目标 PID ack + Restart Manager；`CLOSE_POLL_MS=250`、`CLOSE_RM_RECHECK_EVERY=1`）：
  1. 写请求前清理旧协议残留；请求写入后进入最多 **45 秒（180 ticks）** 的有界等待。结束/中止/重试时用 `CleanupCloseRound(Pids, Nonce)` 按本轮 nonce 清理 request/共享 ack/目标 per-PID ack。
  2. 任一有效 `declined` → **立即安全中止**，显示原因、不调用 `RmShutdown`、不复制任何文件。
  3. 任一有效 `waiting` 或 `exiting` → **确认新协议**（`SeenProtocol=True`），不再进入旧版判定；继续等待至目标进程真正退出（以新的 Restart Manager 会话确认目标 EXE 不再被占用），`exiting` 同样必须 RM 确认；最多 45 秒。
  4. 目标全部退出（任意时刻，含无 ack 自行退出）→ 继续安装并按本轮 nonce 清理协议文件。
  5. **仅当完全没有 `waiting`/`exiting` 且到达 8 秒宽限（`CLOSE_ACK_GRACE_TICKS=32`）** 时，才读取目标 `ArrayReader.exe` 文件版本：`GetVersionComponents` → `PackVersionComponents` → `ComparePackedVersion`；主版本 >0 且 `<= 1.3.0`（`CLOSE_LEGACY_MAJOR=1`、`MINOR=3`、`REVISION=0`、`BUILD=0`，且 build 参与比较）才为 **confirmed legacy**；版本缺失、0、不可解析或 `> 1.3.0` → **UNCONFIRMED**，安全中止、不判定旧版、不请求关闭（不使用已不存在的 `GetFileVersion`）。
  6. 45 秒时已见 `waiting`/`exiting` 但目标仍未退出 → **timeout**；无任何 ack 仍未确认 → **UNCONFIRMED**（不判旧版）。
- **仅 confirmed legacy**：交互模式弹出 `LegacyClosePrompt` 提醒保存并允许取消（默认取消）；用户确认后只调用 **`RmShutdown(session, 0, 0)`（非强制）** 正常请求关闭窗口，等待目标清空约 20 秒（`CLOSE_LEGACY_TICKS=80`）；仍失败则 `LegacyRetryPrompt` 重试/取消。静默模式确认旧版时直接失败（`SilentInstanceRunning`），不调用 `RmShutdown`、不静默关闭旧版、不强杀。
- **UNCONFIRMED**：静默模式直接失败（`UnconfirmedAbort`）；交互模式 `UnconfirmedPrompt` 重试/取消，安全中止，不调用 `RmShutdown`、不改安装文件。
- **超时/拒绝/取消/未确认后的迟到 ack 必须忽略**：结束即停止轮询并用 `CleanupCloseRound(Pids, Nonce)` 按本轮 nonce 清理 request/共享 ack/目标 per-PID ack；不同 nonce 的新请求/新回执保留。重试由用户显式点击（`MB_RETRYCANCEL`，最多 `MAX_CLOSE_ATTEMPTS=6` 次），每次重试使用新 nonce/新 `requested_utc`，开始前清理陈旧残留，结束仅清理本轮。**跨进程无事务的残余窗口**：请求写入前对未知/陈旧文件的初始清理无本轮 nonce，如果另一安装器恰好在该窗口写入新一轮，仍可能被删除；app 侧严格校验 nonce/身份并在失效后等待重试，不写旧回执。取消/拒绝/超时/未确认/静默旧版/仍有目标进程时 `PrepareToInstall` 返回非空，Setup 停在 Preparing 页且**不进入复制**；锁文件未释放或复制失败由 Inno 原生重试/取消处理，不强行覆盖。
- **App/主 Agent 侧交接**（`arrayreader/update_handoff.py` 与 `MainWindow`）：收到有效请求立即写 `waiting`（先 per-PID 再共享），后续写最终 `exiting`/`declined`；采集/录制/保存失败/用户取消/设备忙等写 `declined`+reason 并保持运行；`exiting` 在落盘/释放完成后、真正退出前写入并随后退出；`acked_utc` 不得早于 `requested_utc`；per-PID 文件必须原子写 UTF-8 无 BOM；共享镜像可能被其他实例覆盖。**复修02**：app 将确认框绑定到已受理请求的原始身份，并在确认返回、每个 STOP 前、等待/保存与 exiting 前核对当前请求；请求被撤销/替换/目标 PID 变化时旧确认失效，不写旧回执、不停止目标，按轮次限定清理自己的旧 waiting ack；首次受理仍走 `read_close_request`（8s 期限与 waiting 去重），已受理复核使用不复用该入口的专用检查，因此 9s/30s 仍可确认。应用内更新由任务 02 启动器等待旧 PID 真正退出后再拉起交互式安装器，正常情况下 `PrepareToInstall` 看到 0 个实例，不再额外确认；用户仍看到向导正常目录/选项/摘要页。
- 旧实例处理不使用预请求的保存确认框：新协议由 app 自身的确认/收尾负责；只有 confirmed legacy 才由安装器提醒保存并授权 `RmShutdown`。

## 日志（/LOG）约定

- 原生验收需运行安装器时加 `/LOG="<路径>"`；脚本只记录最小事件名、页号、目录是否就绪和冻结/模式标志，不写目标路径、用户名或 PID：
  `AR: initialize_wizard dir_ready=0`、`AR: page_changed page=<id> dir_ready=<0|1>`、`AR: tasks_page ...`、`AR: ready_memo ...`、`AR: freeze ...`、`AR: ss_install ...`、`AR: ss_post_install ...`、`AR: prepare_install running=...`、`AR: close_request written`、`AR: close_ack status=waiting|exiting|declined src=per-pid|shared`、`AR: close_ack status=none`、`AR: legacy_version state=confirmed|newer|unknown`、`AR: close_wait result=exited|timeout|query_failed`、`AR: close_consent ok=<0|1>`、`AR: legacy_close requested|api_failed|result=exited|timeout`、`AR: prepare_install result=protocol_exited|declined|request_failed|query_failed|timeout|unconfirmed|legacy_exited|silent_legacy_blocked|attempts_exhausted`、`AR: language_write failed=<文件名>`、`AR: language_handoff none=1`。
- 实际 `/LOG` 采集与串联用例（无旧版/新协议空闲/9s/30s/超时/declined/旧版 1.2.2/1.3.0、未知/>1.3.0、静默、取消、改路径）**尚未执行**，见 `未测项.md`。

## 向导品牌资源

- 资源独立放在 `installer/brand/`，**不进入** `[Files]` 复制清单、候选目录、便携 ZIP 或运行时资源；`.iss` 只使用相对路径 `brand\...`，无绝对路径。生成方法：`python -B installer/tools/make_wizard_art.py`（读取 `assets/brand/smillogo.png`，无文字/版本烘焙）；清单/校验由 `tools/check_installer_source.py` 完成。
- `SetupIconFile=..\assets\brand\ArrayReader.ico`；品牌图七档 DPI（100/125/150/175/200/225/250%）。**给后续打包 C 的注意事项**：`installer/brand/`、`installer/tools/make_wizard_art.py`、`installer/ChineseSimplified.isl`、`installer/ArrayReader.iss` 必须一起进入源码清单并保持相对目录；不属于候选目录或便携 ZIP。打包前重跑 `make_wizard_art.py`、静态检查与隔离 ISCC 编译；真实安装/升级/卸载、原生截图、/LOG、DPI、旧实例与协议场景留给候选阶段验收。`install_form.json` 仍只由安装器部署到 `{app}`。
- `installer/brand/` is not in `[Files]`; preserve relative `brand\`/`.isl` paths if copying the source; rerun static checks and an isolated ISCC compile before packaging; native acceptance cannot be replaced by static checks or state models.

## 给主 Agent / App 侧的交接约束

- 冻结协议与 `languages.json`/`installer_state_model.py` 一致；`arrayreader/update_handoff.py` 与 `MainWindow` 由主 Agent 实现：轮询 `update_close_request.json`，校验 schema/kind/规范化目录/PID/nonce/新鲜度；立即写 `waiting`（per-PID 原子写后镜像共享），最终写 `exiting`/`declined` 并回显同一 `target_app_dir`/nonce。
- 安全收尾成功后必须：落盘/停止/释放 → 原子写 ack `exiting`（空 reason）→ 再退出；不能退出写 `declined`+允许的 reason 并保持运行。`declined` 会让安装器立即中止且绝不回退旧版关闭；`exiting` 后仍由 RM 确认真退出（约 45 秒内）。
- `target_app_dir` 规范化约定：绝对路径、反斜杠、无末尾反斜杠（盘符根除外）、保留大小写；双方比较时忽略大小写。风险：app `default_target_app_dir()` 若对 frozen EXE 使用 `resolve()`，而安装器写 `{app}` 原始选择路径，经符号链接/联接安装时可能不一致，候选机需确认路径一致。
- 安装器不写 `settings.ini`、不改主题/工作区/记录/联网授权；只读写 `%LOCALAPPDATA%\ArrayLab\ArrayReader` 下语言交接与 close request/ack，以及目标安装目录。静默模式不弹关闭确认框；只有 confirmed legacy 才可能被 `RmShutdown` 正常请求关闭，且仅在交互授权后。

## 验证状态

- 本轮**未运行安装器**、未运行真实安装/升级，未生成候选或发布包。
- 已执行（本机，源码/隔离）：`python -B tools/check_installer_source.py`；安装器 source/state 测试（`test_ui01/02_installer_source/state`、`test_feedback01_installer_source/state`、新增 `test_rework01_installer_wait.py`）；隔离 ISCC 6.7.3 **语法编译**（dummy `0.0.0-syntaxcheck`，不运行安装器、不写 09_发布；记录体积/SHA-256 后删除 dummy 输入与产物，仅留 `iscc_compile.log` 与 `NOT_FOR_RELEASE.txt`）。本轮证据在 `08_验证/待复验/1.3.0实测反馈01/复修01/installer/`；未改 review 目录。
- **未执行（必须在候选阶段实机验收）**：运行安装器、全新安装、1.2.2/1.3.0 覆盖升级、同版修复、真实旧实例运行/等待确认/拒绝/超时/采集/录制/固件忙、未知/>1.3.0 版本、静默、取消、返回改路径、/LOG 采集、原生全图/左边缘近图（中英、勾选/未勾选、键盘 Tab/空格、点击文字、升级/新装）、100/125/150/175/200/225/250% DPI、高对比、长中文路径、首次启动语言与写失败、卸载、与主 Agent app 侧新协议的端到端交接。详见 `08_验证/待复验/1.3.0实测反馈01/复修01/installer/未测项.md`。
- 状态模型与静态检查只证明源码路径/矩形模型/协议字段/状态迁移成立，不能替代原生安装与真实 Windows 窗口验收。

## 历史记录（被取代的行为）

- 反馈01 的「约 8 秒无 ack 即判旧版并交互 RmShutdown」被复修01 取代：新协议先 `waiting`/`exiting` 确认，8 秒仅在完全无 waiting/exiting 时触发版本门控；只有版本可解析且 `<=1.3.0` 的 confirmed legacy 才可正常关闭，未知/>1.3.0 为 UNCONFIRMED；完整等待上限 45 秒，per-PID ack 优先。
- 反馈01 的 `RunningInstancesPrompt` 预请求保存确认框被移除：新协议由 app 自身确认/收尾；`LegacyClosePrompt` 仅用于 confirmed legacy。
- UI优化02 曾启用 `ShouldSkipPage(wpWelcome)` 与原生 `TasksList`，反馈01 已分别改为始终欢迎页与原生独立 `TNewCheckBox`。
- Prior feedback-01 8-second legacy fallback, pre-request confirmation, Welcome skipping and native `TasksList` were superseded as described above.

