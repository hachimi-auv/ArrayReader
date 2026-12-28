# ArrayReader installer source (ZH / EN) — UI优化02 · A2 返工 + 1.3.0 打包实测

以下为 Inno Setup 6 安装向导的 **UI优化02 A2 源码阶段**记录与静态检查；当时按用户指示不运行 ISCC、不构建 EXE/安装包/ZIP、不修改 1.2.2 已发布目录。**1.3.0 已按用户后续安排实际运行 ISCC 并编译成功，当前打包结果见文末《1.3.0 打包实测》。**
Below is the **UI optimization 02 A2 source-stage** record and static checks; at that time, per instruction, ISCC was not run, no EXE/installer/ZIP was built and the released 1.2.2 assets were untouched. **For 1.3.0 the user later authorised packaging; ISCC was actually run and compiled successfully — see “1.3.0 packaging results” at the end.**

## 工具链与最低版本（源码核对，不运行 ISCC）

- 本机安装目录 `C:\\Users\\23111\\AppData\\Local\\Programs\\Inno Setup 6`：`whatsnew.htm` 最新条目为 **Inno Setup 6.7.3 (2026-05-26)**；`ISCC.exe`/`Compil32.exe` 的 PE VersionInfo 为 0.0.0.0，版本取自同一安装目录的官方修订记录。
- 本脚本采用的最低语法基线为 **Inno Setup 6.5.2**：`x64compatible`（6.3.0 起）以及 PNG 格式 `WizardImageFile` / `WizardSmallImageFile`（6.5.2 起）；本机 6.7.3 满足。`WizardStyle=modern`、`WizardImageFile`、`WizardSmallImageFile`、`WizardSelectTasks`、`CurPageChanged`、`ShouldSkipPage`、`UpdateReadyMemo` 均为该基线可用语法。
- Local toolchain: `whatsnew.htm` in `C:\\Users\\23111\\AppData\\Local\\Programs\\Inno Setup 6` lists **Inno Setup 6.7.3 (2026-05-26)** as the newest release; PE VersionInfo of ISCC.exe is 0.0.0.0, so the version is taken from that bundled official revision history.
- Minimum syntax baseline: **Inno Setup 6.5.2** (`x64compatible` since 6.3.0 and PNG wizard images since 6.5.2). The local 6.7.3 satisfies it. All directives/events used here are available at that baseline.

## 语言文件来源（与实际脚本一致）

- 简体中文：使用 installer 目录内随源保存的 `ChineseSimplified.isl`，文件头注明取自官方 `jrsoftware/issrc` 的 `is-6_7_3` `Files/Languages/Unofficial/ChineseSimplified.isl`（Unofficial 翻译，6.5.0+ 消息）；本机编译器 `Languages\\` 目录**没有** `ChineseSimplified.isl`，因此不能写成 `compiler:Languages\\ChineseSimplified.isl`。
- English：使用编译器自带的 `compiler:Default.isl`。
- `languages.json` 的 `messages_file` 与此一致（zh-CN → `ChineseSimplified.isl`，en-US → `compiler:Default.isl`）；旧版本 README 误写为两者都来自 Inno 自带文件，现已修正。
- Chinese uses the repo-local `ChineseSimplified.isl` (header: from official `jrsoftware/issrc` `is-6_7_3` `Files/Languages/Unofficial/ChineseSimplified.isl`, unofficial translation, 6.5.0+ messages). The local compiler `Languages\\` folder has no Simplified Chinese file, so `compiler:Languages\\ChineseSimplified.isl` would fail and is not used.
- English uses the compiler-bundled `compiler:Default.isl`. The README and `languages.json` now match the `.iss`.

## 页面顺序与升级跳页

- 修改前（源码推断，未在本机打开真实向导）：语言选择对话框 → Welcome → Select Destination Location → Select Additional Tasks → Ready to Install → Installing → Finished。无 License/Components/Program Group/User Info/Info 页（未定义相关条目或已禁用）。
- 修改后：同一顺序；**显式 `DisableWelcomePage=no` 启用欢迎页**，全新安装保留品牌 Welcome 首屏（侧图+短文案）；**升级/修复**（默认目录或返回后选择的目录已有 `ArrayReader.exe`）由 `ShouldSkipPage(wpWelcome)` 跳过 Welcome，直接进入安装位置/选项，不增加额外点击。**显式 `DisableDirPage=no`** 保证安装位置页始终可用：升级也能返回该页，已有目录由 `UsePreviousAppDir=yes` 预填。语言选择仍只有一次（`ShowLanguageDialog=yes`，不增加第二个语言下拉框）。
- 静默安装：没有新增 `NextButtonClick`/确认对话框/交互；`/SILENT`、`/VERYSILENT`、`skipifsilent` 与语言写盘逻辑保持原样。`ShouldSkipPage` 只影响向导页显示；`CurPageChanged` 只在真实页面切换时更新说明/勾选状态。
- Before (source inference, real wizard not opened here): language dialog → Welcome → Select Destination Location → Select Additional Tasks → Ready to Install → Installing → Finished. No License/Components/Program Group/User Info/Info pages.
- After: same order. Explicit `DisableWelcomePage=no` enables Welcome, so a **fresh install** keeps the branded screen (side art + short copy); **upgrade/repair** (the default or re-selected destination already has `ArrayReader.exe`) skips it via `ShouldSkipPage(wpWelcome)`. Explicit `DisableDirPage=no` keeps Select Directory available to upgrades as well, with the previous folder prefilled by `UsePreviousAppDir=yes`. Language is still selected only once.
- Silent installs add no `NextButtonClick`/prompt: `/SILENT`, `/VERYSILENT`, `skipifsilent` and language handoff behave as before. `ShouldSkipPage` only affects visible pages; `CurPageChanged` only updates notes/task state when a page is actually shown.

## 各页可见变化

- **语言选择**：保留系统语言预选与简体中文/English 手动选择；向导与软件语言关系在首个可定制页（新装 Welcome；升级 SelectDir）及安装选项页说明。
- **欢迎（仅新装）**：`WizardStyle=modern`、SMIL 侧图、`安装 ArrayReader`/`Install ArrayReader` 一句用途 + “仅为当前用户安装” + 首次启动使用本次语言并在命令面板切换的说明。升级时“更新或修复（保留现有设置）”的措辞在选项页和摘要页，不虚构旧版号。
- **安装位置**：说明仅为当前用户安装、向导与首次启动语言关系；路径无效/不可写时返回修改或选择其他位置；中英均以原生 DirEdit/浏览按钮呈现，路径长时可完整滚动。
- **安装选项**：原生任务列表，桌面快捷方式始终默认不勾选（`UsePreviousTasks=no`）；`changelanguage` 仅升级/修复显示且默认不勾选，标题为“同时将软件语言更改为「简体中文」”/“Also change the app language to English”。说明**不再放在任务列表下方**，而是复用页面原生顶部说明控件 `WizardForm.SelectTasksLabel`（`[Code]` 中 `OptionsNote` 只是该控件的别名，不创建新的 `TNewStaticText`）：新装用 `LanguageAppNote`（首次启动语言与命令面板切换）+ 桌面默认不勾选；升级用 `OptionsUpgradeNote`（保留主题/工作区/记录/联网设置；不勾选语言则保留原语言；桌面默认不勾选）。`InitializeWizard` 记录原生基准高度/列表顶部与高度；每次进入 `wpSelectTasks`（包括返回改目录后重入）用 `WizardForm.AdjustLabelHeight` 重新量文字，按基准公式移动/缩短任务列表，保留最小高度并检查父页面 `ClientHeight`；极端字体放不下时回退到原生短提示和基准布局，避免越界、重叠和重复累计缩短。
- **准备安装**：`UpdateReadyMemo` 只显示可确定信息：产品与构建变量版本、模式（全新安装/更新或修复）、最终选择的目录、快捷方式、软件语言处理。返回改目录后重新进入选项页：非升级目录会执行 `WizardSelectTasks('!changelanguage')` 清除残留勾选；摘要随之刷新。
- **正在安装**：沿用 Inno 原生真实进度条、当前动作与取消行为；仅改短标题/说明（“正在安装 ArrayReader，请稍候”），无假倒计时。
- **完成**：标题沿用 Inno 原生 `FinishedHeadingLabel`；成功正文只在**正常完成**（`YesRadio/NoRadio` 都不可见，即不需要原生重启）时替换，按复制前冻结的 `FrozenUpgrade` 选“已安装完成”或“更新或修复完成，保留设置”。需要重启时 `YesRadio/NoRadio` 可见，`UpdateFinishedText` 直接退出，原生重启提示与选择完整保留；失败/取消走原生准备页或退出流程，不触达正常完成覆盖。未勾选 `desktopicon` 时只使用 `FinishedFreshBodyStart`（仅开始菜单，不承诺桌面快捷方式）；勾选才使用提及桌面快捷方式的 `FinishedFreshBody`。覆盖正文后用原生 `AdjustLabelHeight(FinishedLabel)` 并模仿 `ChangeFinishedLabel` 的 `IncTopDecHeight(RunList, ...)` 移动/缩放启动复选框列表并保持底部锚定；若 `RunList.Height < ScaleY(40)` 则回退到原正文与原列表位置。`[Run]` 的 postinstall 复选框由 `{cm:LaunchApplication}` = “启动 ArrayReader”/“Launch ArrayReader”，不立即启动也可从开始菜单进入。
- **Per-page summary**: language dialog unchanged; Welcome is explicitly enabled (`DisableWelcomePage=no`) for fresh installs and skipped for upgrades, with SMIL side art; Select Directory is explicitly always available (`DisableDirPage=no`) so upgrades can return with the existing folder prefilled; Install Options reuses the native top `SelectTasksLabel` (no new label), measures text and reflows/shrinks the native task list from captured baselines with overlap/height/page-bound guards, and clears leftover change-language selection on a fresh destination; Ready uses a compact custom memo with only known facts; Installing uses native progress/cancel with shorter copy; Finished overrides only normal completion (restart radios present means untouched), adjusts the label and RunList height so the Launch ArrayReader checkbox stays inside the page, and promises the desktop shortcut only when `desktopicon` is checked. The desktop shortcut is always unchecked by default; `changelanguage` is upgrade-only, unchecked by default, and never survives a destination change.

## 向导品牌资源

- 资源独立放在 `installer/brand/`，**不进入** `[Files]` 复制清单、候选目录、便携 ZIP 或运行时资源；`.iss` 只使用相对路径 `brand\\...`，无绝对路径。
- 生成方法：`python -B installer/tools/make_wizard_art.py`，读取现有 `assets/brand/smillogo.png`（透明 SMIL 图形），无文字/版本/路径/按钮烘焙，白底 + 低对比蓝青点阵 + 少量亮点；请勿手改 PNG，改生成脚本后重跑。
- 尺寸：侧图 202×386、269×515、336×643、403×772、430×824、498×953、534×1022（对应 100/125/150/175/200/225/250% DPI，aspect 164:314）；页头小图 58、77、97、116、124、143、159（正方形）。`WizardImageFile` 与 `WizardSmallImageFile` 用逗号列出七档，供 Inno 按实际 DPI 选择；较旧 6.5.2–6.5.x 的图区略小也能缩小显示。
- 清单/校验：`installer/brand/resources.json` 记录角色、DPI、尺寸、SHA-256、源素材与生成器；`tools/check_installer_source.py` 校验引用、文件存在、PNG 可读、尺寸/SHA 与“未进入 [Files]”。
- 素材来源与可编辑性：原稿为仓库 `assets/brand/smillogo.png`（已有 SMIL 图形，未改）；可编辑生成方法为 `installer/tools/make_wizard_art.py`（纯 Pillow 绘制，无网络/绝对路径）。`SetupIconFile=..\\assets\\brand\\ArrayReader.ico`、应用 EXE 图标与向导图使用同一 SMIL 视觉；产品名仍由 Inno 原生文本显示，不烘焙文字。
- **给后续打包 C 的注意事项**：① `installer/brand/`、`installer/tools/make_wizard_art.py`、`installer/ChineseSimplified.isl`、`installer/ArrayReader.iss` 必须一起进入源码发布/源文件清单并保持相对目录；它们不属于候选目录或便携 ZIP。② `build_installer.ps1` 只调用 `validate_build_input.py`（候选校验）和 ISCC；向导图由 ISCC 从 `.iss` 所在目录读取，不需要复制到候选。③ 若把安装器源复制到别处构建，必须保留 `brand\\` 相对路径与 `.isl`。④ 打包前请重新运行 `make_wizard_art.py`、静态检查与离线预览；实际编译/安装/升级/卸载与各 DPI 原生截图留给打包阶段实机验收，不能以设计预览代替。⑤ `install_form.json` 仍只由安装器部署到 `{app}`，便携候选/ZIP 不含它。
- Independent location: `installer/brand/` is **not** in `[Files]`, the candidate tree, portable ZIP or runtime resources; the `.iss` uses only relative `brand\\...` paths. Generator reads the existing transparent `assets/brand/smillogo.png`, bakes no text/version/path/buttons, and writes plain white backgrounds with low-contrast blue/cyan sensor dots and a few highlights. Sizes cover seven DPI steps. `installer/brand/resources.json` lists role/DPI/size/SHA-256/source/generator and the static checker validates references, readability, dimensions and SHA. **Notes for packaging (C)**: include `installer/brand/`, the generator, `ChineseSimplified.isl` and `ArrayReader.iss` together in source manifests; never add these images to the candidate; preserve relative `brand\\` and `.isl` paths if copying the installer source; rerun generator/static checks/preview before compiling. Actual compile, install, upgrade, uninstall and native DPI screenshots remain packaging-stage work and cannot be replaced by the design preview.

## 行为保持与升级状态

- 保持 `AppId`、`AppPublisher`、`PrivilegesRequired=lowest`、`{localappdata}\\Programs\\ArrayReader`、x64 架构、开始菜单/卸载、`DefaultGroupName`、输出命名与三个必填构建参数（`ARRAYREADER_VERSION/INPUT_DIR/OUTPUT_DIR`）、候选校验与 `UsePreviousAppDir=yes`。
- 保持 `UsePreviousTasks=no`、`ShowLanguageDialog=yes`、快捷方式不带 `--lang`、`nowait postinstall skipifsilent`；桌面快捷方式任务每次默认不勾选（not inherited from a previous installation）。新增显式 `DisableWelcomePage=no` 与 `DisableDirPage=no`，升级跳过 Welcome 仍仅由 `ShouldSkipPage(wpWelcome)` 的 `IsUpgrade` 决定。
- 升级判定：任务页/摘要页可看当前最终 `{app}` 的 `ArrayReader.exe`；**ssInstall（复制前）调用 `FreezeUpgradeState` 冻结**，`ssPostInstall` 只使用 `FrozenUpgrade`，绝不在复制后重查 EXE。
- 语言交接：全新安装成功后写 `%LOCALAPPDATA%\\ArrayLab\\ArrayReader\\install_language.txt`；普通升级/修复默认不写；只有明确勾选 `changelanguage` 才写 `language_override.txt`。写失败提示区分新装（回退系统语言）与升级（保留原有软件语言），不崩溃、不改其他设置。
- 安装器不触碰主题、工作区、记录或联网授权（`settings.ini` 不写入；不授予任何联网许可）；`install_form.json` 仍仅由安装器部署到 `{app}`，便携版/ZIP 不含该文件，更新选包与旧版识别逻辑不变。
- The installer preserves AppId/AppPublisher/lowest privileges/per-user default dir/x64/uninstall/start-menu/output naming/build parameters and `UsePreviousAppDir=yes`. `UsePreviousTasks=no`, `ShowLanguageDialog=yes`, no `--lang` shortcut and `nowait postinstall skipifsilent` stay. Task visibility is based on the current final `{app}`; upgrade state is frozen at `ssInstall` before copying and `ssPostInstall` uses only `FrozenUpgrade`. Fresh successful installs write `install_language.txt`; upgrades write `language_override.txt` only for the explicit task. Failure messages distinguish fresh fallback vs upgrade keep-current; no crash and no other settings changed. The installer never writes theme/workspace/records/network consent and still deploys `install_form.json` only into `{app}`.

## 静态阶段与验证状态（未编译/未安装）

- 本轮（UI优化02 返工）没有运行 ISCC、`build_installer.ps1`、PyInstaller、安装、升级、卸载或真实向导截图；上文的页面外观来自 `.iss`、ISL 消息和设计预览，不是原生运行截图。
- 已执行：`python -B tools/check_installer_source.py`（静态+资源+消息校验，UI优化02 扩展为 48 项）、`tests/test_ui02_installer_state.py`（新增：显式指令、选项页边界/大字体/返回目录重算、完成页正常/重启/快捷方式）、`tests/test_ui02_installer_source.py`（源码独立复核与静态证据）、以及保留的 `tests/test_ui01_installer_state.py`、`tests/test_ui01_installer_source.py`、`tests/test_bilingual02_rework.py`、`tests/test_feedback01_ui_sim.py` 回归。
- 设计预览：`08_验证/待复验/UI优化02/installer/逐页设计预览.html`（离线双语，明确标注“设计预览，未运行安装器”），由实际 `.iss` 文本/ISL 消息和 `installer/brand/` 图像生成；不能替代实际编译安装。
- **仍待以后打包实测**：ISCC 编译（含 Inno 6.5.2/6.7.3）、原生默认/自定义向导截图、100/125/150/200% DPI、小屏、键盘与高对比、新装、1.2.2 覆盖升级、同版修复、静默、取消、卸载、首次启动语言、语言写失败和真实路径权限/占用/长路径。清单见证据目录 `未测项.md`。
- Not run this round: ISCC, `build_installer.ps1`, PyInstaller, installation, upgrade, uninstall or real wizard screenshots. Executed and unexecuted checks are listed in the delivery evidence; the offline HTML preview is explicitly a design preview generated from actual script strings/images, not a real installer run. UI优化02 A2 adds explicit `DisableWelcomePage=no` / `DisableDirPage=no`, reuses native `SelectTasksLabel` for the options note with baseline-guarded reflow, and limits custom finish text to normal completion while shifting `RunList` for the launch checkbox and conditionally mentioning the desktop shortcut.

## UI优化02 A2 · 返工要点（源码阶段，未编译/未安装）

- 显式页面指令：`DisableWelcomePage=no`、`DisableDirPage=no`；新装保留 Welcome，升级/修复继续按 `ShouldSkipPage(wpWelcome)` + `IsUpgrade` 跳过，升级亦可返回安装位置页并沿用已有目录预填。
- 选项页说明：复用原生 `WizardForm.SelectTasksLabel`（`OptionsNote` 为别名，不新建控件）；`InitializeWizard` 保存原生基准，`UpdateTasksNote` 用 `AdjustLabelHeight` 后从基准重算 `TasksList.Top/Height`，在 `ScaleY(48)` 最小高度、说明/列表不重叠与父页面 `ClientHeight` 边界检查失败时回退原生短提示，防止越界/累计缩短。
- 完成页：只在正常完成（`YesRadio/NoRadio` 不可见）覆盖正文；重启、错误、取消与原生向导流程保持。未勾选桌面快捷方式时用 `FinishedFreshBodyStart`（只提开始菜单）；`RunList` 按正文高度移动并保持底部锚定，过小则回退原正文与原位置；标题沿用原生 `FinishedHeadingLabel`。
- 验证边界：静态检查与状态模型只证明源码路径/矩形模型成立；原生 `AdjustLabelHeight`/`IncTopDecHeight`、各 DPI 下真实布局、真实安装/升级/静默/取消/重启仍需在用户安排打包后实机验证。


## 1.3.0 打包实测（2026-12-28，当前状态）

- 本轮已按用户安排运行 Inno Setup 6.7.3 ISCC 并编译成功（48.078 秒），生成 `ArrayReader-1.3.0-win-x64-setup.exe`（52,402,080 字节，SHA-256 `d597af47d13b88c1b5ff367cc63288e710ff9591e2480e0766eabc9f991fc7d3`，ProductVersion 1.3.0，未签名 NotSigned）。
- 安装器输入为已校验的 1.3.0 stage；7 档品牌侧图/页头图与 `ChineseSimplified.isl` 均从本 `installer/` 源码目录读取，不进入候选目录、便携 ZIP 或安装目录（应用自身图标在 `_internal/resources/brand/`，属正常应用资源）；`install_form.json` 仅由安装器写入安装目录。
- 未在干净机执行真实安装、升级或卸载；原生向导截图、各 DPI、长文本、静默/取消、1.2.2 覆盖升级、卸载与首次启动语言仍待实机验收；安装器未代码签名。
- 详细打包/回归/发布核对证据：`08_验证/待复验/发布1.3.0/host`；发布说明见 `09_发布/上位机/1.3.0/发布说明.md`。
