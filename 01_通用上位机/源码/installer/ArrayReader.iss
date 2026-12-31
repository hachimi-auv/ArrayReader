; ZH: ArrayReader Windows 安装向导源码（Inno Setup 6.7.3 本地工具链；最低语法基线 6.5.2：PNG向导图与 x64compatible）。
; EN: ArrayReader Windows installer wizard source (local Inno Setup 6.7.3; minimum syntax baseline 6.5.2 for PNG wizard images and x64compatible).
; ZH: 1.3.0实测反馈01：源码阶段做静态检查与隔离 ISCC 语法编译；不运行安装器、不生成发布物、不写发布目录。真实安装/升级验收待候选包。
; EN: 1.3.0 field feedback 01: source stage performs static checks and an isolated ISCC syntax compile only; the installer is not run, no release is produced, and the release folder is not written. Native install/upgrade acceptance stays pending a candidate build.
; ZH: 工作台05：新增独立“软件更新”向导页与一次性更新偏好交接文件；退出时自动安装默认禁用，仅显式 /DARRAYREADER_ENABLE_EXIT_AUTO=1 的隔离测试构建可选择第4档（仍受 app 侧能力判定约束）。
; EN: Workbench 05: adds an independent Software Updates wizard page and a one-shot update preference handoff; update-on-exit is disabled by default and can be selected only in an isolated test build compiled with /DARRAYREADER_ENABLE_EXIT_AUTO=1 (still gated by app-side capability).
; ZH: 本向导以当前用户范围安装（PrivilegesRequired=lowest），语言意向写到当前用户 LocalAppData，
; ZH: 与 app.py 的 QSettings(QStandardPaths.AppConfigLocation) 同一用户目录，避免提升后写错用户。
; EN: This wizard installs per user (PrivilegesRequired=lowest). Language intent goes to the current user's
; EN: LocalAppData, the same user scope as QSettings(QStandardPaths.AppConfigLocation), never another account.
#ifndef ARRAYREADER_VERSION
  #error ARRAYREADER_VERSION must be defined (e.g. ISCC /DARRAYREADER_VERSION=1.2.3)
#endif
#ifndef ARRAYREADER_INPUT_DIR
  #error ARRAYREADER_INPUT_DIR must be defined (validated candidate onedir input)
#endif
#ifndef ARRAYREADER_OUTPUT_DIR
  #error ARRAYREADER_OUTPUT_DIR must be defined (explicit output directory)
#endif
; ZH: 版本、输入目录和输出目录均为独立必填构建参数；本文件不再固化旧版本号或历史包路径。
; EN: Version, input dir and output dir are independent mandatory build arguments; no baked legacy version/path remains.
#define AppName "ArrayReader"

#ifdef ARRAYREADER_ENABLE_EXIT_AUTO
  #define ARRAYREADER_EXIT_AUTO_AVAILABLE 1
#else
  #define ARRAYREADER_EXIT_AUTO_AVAILABLE 0
#endif

[Setup]
AppId={{B7A7C55F-0C65-4B4D-9B03-53A6AA88E1D1}
AppName={#AppName}
AppVersion={#ARRAYREADER_VERSION}
AppPublisher=ArrayLab
DefaultDirName={localappdata}\Programs\ArrayReader
DefaultGroupName=ArrayReader
DisableProgramGroupPage=yes
OutputDir={#ARRAYREADER_OUTPUT_DIR}
OutputBaseFilename=ArrayReader-{#ARRAYREADER_VERSION}-win-x64-setup
Compression=lzma2
SolidCompression=yes
; ZH: 只做明亮中性的 modern 向导；不启用 dynamic/dark，因为本机尚未实机验证暗色下所有原生输入和弹窗。
; EN: Light neutral modern wizard only; dynamic/dark is not enabled because native inputs/popups under dark have not been exercised on a real install.
WizardStyle=modern
; ZH: 竖向导图只在 Welcome/Finished 显示；页头小图用于中间页。均为相对 installer 目录的独立 PNG，不进候选目录。
; EN: Side artwork is shown on Welcome/Finished; the small header image is used on inner pages. Both are independent PNGs relative to the installer source directory and never enter the candidate.
WizardImageFile=brand\wizard_side_100.png,brand\wizard_side_125.png,brand\wizard_side_150.png,brand\wizard_side_175.png,brand\wizard_side_200.png,brand\wizard_side_225.png,brand\wizard_side_250.png
WizardSmallImageFile=brand\wizard_small_100.png,brand\wizard_small_125.png,brand\wizard_small_150.png,brand\wizard_small_175.png,brand\wizard_small_200.png,brand\wizard_small_225.png,brand\wizard_small_250.png
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
SetupIconFile=..\assets\brand\ArrayReader.ico
; ZH: 语言选择对话框出现在首个可定制页面前；不重复提供第二个语言下拉框。
; EN: The language dialog appears before the first customisable page; no second language combo box is added.
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage
UninstallDisplayIcon={app}\ArrayReader.exe
UsePreviousAppDir=yes
UsePreviousGroup=yes
; ZH: 不继承上次安装的附加任务选择 → 桌面快捷方式每次默认不勾选，避免升级时被旧记录误勾选。
; EN: Do not inherit previous task selections -> the desktop shortcut starts unchecked on every install instead of being restored from old state.
UsePreviousTasks=no
; ZH: 显式启用欢迎页且不注册 ShouldSkipPage：欢迎页始终显示，文案对新装与升级都成立；欢迎页不再探测 {app}。
; EN: Welcome is explicitly enabled with no ShouldSkipPage: it always shows with copy valid for both fresh installs and updates, and never probes {app}.
DisableWelcomePage=no
; ZH: 显式保留安装位置页。升级也能返回此页并沿用已有目录预填；不使用自动跳过。
; EN: Explicitly keep the install-location page. Upgrades can return to it with the existing folder prefilled; automatic hiding is disabled.
DisableDirPage=no
; ZH: 旧实例由 [Code] 的 Restart Manager + 新协议请求处理；关闭 Inno 内置自动关闭/重启，避免静默自动关旧版和与 [Run] 重复启动。
; EN: Running instances are handled in [Code] via Restart Manager + the new close protocol; Inno's automatic close/restart is disabled to avoid silent legacy closes and duplicate launches with [Run].
CloseApplications=no
RestartApplications=no

[Languages]
; ZH: 中文使用 installer 目录内随源保存的 ChineseSimplified.isl（取自官方 jrsoftware/issrc is-6_7_3 的 Unofficial 翻译，6.5.0+ 消息）；本机编译器 Languages 目录不含简体中文，不能写成 compiler: 路径。
; EN: Chinese uses ChineseSimplified.isl stored next to the installer source (taken from the official jrsoftware/issrc is-6_7_3 Unofficial translation, 6.5.0+ messages); the local compiler Languages folder has no Simplified Chinese file, so it must not use a compiler: path.
; EN: English uses the compiler bundled Default.isl.
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; ZH: 标准向导消息按语言覆盖：欢迎/位置/安装选项/准备/安装/完成页只保留短标题和一段可执行说明。
; EN: Standard wizard messages overridden per language: Welcome/Location/Options/Ready/Installing/Finished keep one short title and one actionable paragraph.
chinesesimplified.WelcomeLabel1=安装 ArrayReader
chinesesimplified.WelcomeLabel2=连接阵列读出板，查看实时热图并回放采集记录。%n%n仅为当前用户安装。接下来可确认安装位置、快捷方式和软件语言；若所选文件夹已有 ArrayReader，将按更新或修复处理并保留现有设置。
chinesesimplified.WizardSelectDir=选择安装位置
chinesesimplified.SelectDirDesc=ArrayReader 将安装到哪里？
chinesesimplified.SelectDirLabel3=ArrayReader 将仅为当前用户安装到以下文件夹。全新安装的软件首次启动将使用本次选择的语言；更新或修复默认保留原有软件语言，可在下一步选择是否更改。
chinesesimplified.SelectDirBrowseLabel=继续请点“下一步”，或点“浏览”选择其他文件夹；路径无效或不可写时请返回修改或选择其他位置。%n%n安装选项和准备页摘要会按所选文件夹是否为已有安装更新；已有安装默认保留软件语言，只有勾选“同时更改软件语言”才会更改。
chinesesimplified.WizardSelectTasks=安装选项
chinesesimplified.SelectTasksDesc=选择快捷方式和语言处理
chinesesimplified.SelectTasksLabel2=选择要执行的附加任务，然后点“下一步”。
chinesesimplified.WizardReady=准备安装
chinesesimplified.ReadyLabel1=请确认以下安装设置，然后点“安装”。
chinesesimplified.ReadyLabel2a=点“安装”继续，或点“上一步”检查并更改设置。
chinesesimplified.ReadyLabel2b=点“安装”继续。
chinesesimplified.WizardInstalling=正在安装
chinesesimplified.InstallingLabel=正在安装 ArrayReader，请稍候。
chinesesimplified.FinishedHeadingLabel=ArrayReader 安装完成
chinesesimplified.FinishedLabel=ArrayReader 安装完成。可从开始菜单启动。
english.WelcomeLabel1=Install ArrayReader
english.WelcomeLabel2=Connect a readout board, view live heatmaps and replay recordings.%n%nInstall for the current user only. On the next pages you can confirm the location, shortcuts and app language; if the chosen folder already contains ArrayReader, it will be updated or repaired with existing settings kept.
english.WizardSelectDir=Choose Install Location
english.SelectDirDesc=Where should ArrayReader be installed?
english.SelectDirLabel3=ArrayReader will be installed for the current user only into the following folder. On a fresh install the app starts in the selected language; updates and repairs keep the current app language unless you choose to change it on the next page.
english.SelectDirBrowseLabel=Click Next to continue, or Browse to choose another folder. If the path is invalid or not writable, go back and choose another location.%n%nThe install options and Ready summary follow whether the chosen folder already contains ArrayReader; an existing install keeps its app language unless Also change the app language is checked.
english.WizardSelectTasks=Install Options
english.SelectTasksDesc=Choose shortcuts and language handling
english.SelectTasksLabel2=Select the additional tasks to perform, then click Next.
english.WizardReady=Ready to Install
english.ReadyLabel1=Review the installation settings below, then click Install.
english.ReadyLabel2a=Click Install to continue, or Back to review and change the settings.
english.ReadyLabel2b=Click Install to continue.
english.WizardInstalling=Installing
english.InstallingLabel=Please wait while ArrayReader is being installed.
english.FinishedHeadingLabel=ArrayReader installed
english.FinishedLabel=ArrayReader setup is complete. You can start it from the Start menu.

[CustomMessages]
; ZH: 以下 CustomMessages 均由下方 [Code]/[Tasks]/[Run]/[Icons] 真实调用，不存在只定义不展示的文案。
; EN: Every CustomMessage below is actually used by [Code]/[Tasks]/[Run]/[Icons]; none is left defined but unused.
; ZH: 语言与选项文案。
; EN: Language and options copy.
chinesesimplified.LanguageAppNote=软件首次启动将使用本次选择的语言。之后可在命令面板切换。
english.LanguageAppNote=The app will start in the selected language. You can change it later in the Command Palette.
chinesesimplified.ChangeLanguageTask=同时将软件语言更改为「简体中文」
english.ChangeLanguageTask=Also change the app language to English
chinesesimplified.OptionsGroupShortcuts=附加快捷方式：
english.OptionsGroupShortcuts=Additional shortcuts:
chinesesimplified.DesktopTask=创建桌面快捷方式(&D)
english.DesktopTask=Create a &desktop shortcut
chinesesimplified.OptionsDesktopNote=桌面快捷方式默认不勾选。
english.OptionsDesktopNote=The desktop shortcut is off by default.
chinesesimplified.OptionsUpgradeNote=此目录已有 ArrayReader：将更新或修复，并保留主题、工作区、记录和联网设置。不勾选“同时更改软件语言”将保留原有软件语言。桌面快捷方式默认不勾选。
english.OptionsUpgradeNote=ArrayReader already exists in this folder: it will be updated or repaired while keeping themes, workspace, recordings and network settings. Leave the app-language change unchecked to keep the current app language. The desktop shortcut is off by default.
chinesesimplified.OptionsShortNote=桌面快捷方式默认不勾选；更新或修复默认保留软件语言。
english.OptionsShortNote=The desktop shortcut is off by default; updates and repairs keep the current app language by default.
chinesesimplified.LaunchApplication=启动 ArrayReader
english.LaunchApplication=Launch ArrayReader
chinesesimplified.LanguageWriteFailed=无法写入安装语言文件 %1；首次启动将按系统语言回退。
english.LanguageWriteFailed=Could not write the installation language file %1; the first start will fall back to the system language.
; ZH: 升级写入 language_override.txt 失败时不能套用新装回退措辞：已有用户继续使用原有软件语言。
; EN: A failed upgrade language_override.txt write must not reuse the fresh-install fallback wording: existing users keep their current app language.
chinesesimplified.LanguageWriteFailedUpgrade=无法写入语言切换文件 %1；ArrayReader 将继续使用原有软件语言。
english.LanguageWriteFailedUpgrade=Could not write the language override file %1; ArrayReader will keep its current app language.
; ZH: 准备页摘要文案。
; EN: Ready-page summary copy.
chinesesimplified.SummaryModeLabel=模式：
english.SummaryModeLabel=Mode: 
chinesesimplified.SummaryModeFresh=全新安装
english.SummaryModeFresh=Fresh install
chinesesimplified.SummaryModeUpgrade=更新或修复（保留现有设置）
english.SummaryModeUpgrade=Update or repair (existing settings kept)
chinesesimplified.SummaryTargetLine=安装位置：%1
english.SummaryTargetLine=Destination: %1
chinesesimplified.SummaryShortcutLabel=快捷方式：
english.SummaryShortcutLabel=Shortcuts: 
chinesesimplified.SummaryShortcutDesktop=开始菜单 + 桌面快捷方式
english.SummaryShortcutDesktop=Start menu + desktop shortcut
chinesesimplified.SummaryShortcutStart=仅开始菜单（桌面快捷方式未勾选）
english.SummaryShortcutStart=Start menu only (desktop shortcut not selected)
chinesesimplified.SummaryLanguageLabel=软件语言：
english.SummaryLanguageLabel=App language: 
chinesesimplified.SummaryLangFresh=首次启动使用本次安装语言，之后可在命令面板切换。
english.SummaryLangFresh=Uses the selected setup language on first start; change it later in the Command Palette.
chinesesimplified.SummaryLangUpgradeKeep=保留原有软件语言（不更改）。
english.SummaryLangUpgradeKeep=Keeps the current app language (unchanged).
chinesesimplified.SummaryLangUpgradeChange=将更改为本次安装语言，并在首次启动生效。
english.SummaryLangUpgradeChange=Changes to the selected setup language, effective on next start.
; ZH: 软件更新偏好页与一次性交接（工作台05）；页内仅使用原生单选/复选与自动换行说明，不复制主题或完整设置页。
; EN: Software update preference page and one-shot handoff (workbench 05); the page uses only native radio/check controls and wrapped notes, never a copy of themes or full settings.
chinesesimplified.UpdatePolicyPageCaption=软件更新
english.UpdatePolicyPageCaption=Software Updates
chinesesimplified.UpdatePolicyPageDesc=选择 ArrayReader 何时检查与安装更新。以后可在首选项中更改。
english.UpdatePolicyPageDesc=Choose when ArrayReader checks for and installs updates. You can change this later in Preferences.
chinesesimplified.UpdateScopeNote=仅限 ArrayReader 上位机，不含固件或组件。
english.UpdateScopeNote=ArrayReader app only; firmware and extensions are excluded.
chinesesimplified.UpdateModeManual=手动检查（不自动检查）
english.UpdateModeManual=Manual check (no automatic checks)
chinesesimplified.UpdateModeCheckStartup=每次启动时检查（推荐）
english.UpdateModeCheckStartup=Check at startup (recommended)
chinesesimplified.UpdateModeDownloadAsk=自动下载，安装前询问
english.UpdateModeDownloadAsk=Download automatically, ask before installing
chinesesimplified.UpdateModeUpdateOnExit=退出时自动更新
english.UpdateModeUpdateOnExit=Update automatically on exit
chinesesimplified.UpdateModeUpdateOnExitUnavailable=退出时自动更新（暂未启用，仅下载后确认）
english.UpdateModeUpdateOnExitUnavailable=Update on exit (not enabled; confirm only)
chinesesimplified.UpdateManualNetCheck=仅在点击“立即检查”时允许联网
english.UpdateManualNetCheck=Allow network only for Check now
chinesesimplified.UpdateChangeCheck=更改更新方式(&C)
english.UpdateChangeCheck=&Change update settings
chinesesimplified.UpdateKeepNote=默认沿用现有设置；勾选“更改更新方式”后才覆盖。
english.UpdateKeepNote=Kept by default; tick Change update settings to override.
chinesesimplified.UpdateModeHintManualOffline=不会自动检查或联网；点击“立即检查”时再询问是否联网。
english.UpdateModeHintManualOffline=No automatic checks or network; Check now asks before using the network.
chinesesimplified.UpdateModeHintManualOnline=仅当您点击“立即检查”时联网，不会自动检查或下载。
english.UpdateModeHintManualOnline=Network only when you click Check now; nothing checks or downloads automatically.
chinesesimplified.UpdateModeHintCheckStartup=每次正常启动联网检查一次；下载和安装前会先询问。选择即授权联网检查。
english.UpdateModeHintCheckStartup=Checks once at each normal startup; download and install ask first. Selecting this authorises the network check.
chinesesimplified.UpdateModeHintDownloadAsk=启动时检查并在后台下载校验；准备好后再询问是否安装。选择即授权联网检查与下载。
english.UpdateModeHintDownloadAsk=Checks at startup, downloads and verifies in the background, then asks before installing. Selecting this authorises network check and download.
chinesesimplified.UpdateModeHintUpdateOnExit=启动时检查并后台下载；仅在主动正常退出且无采集、录制、固件等任务时自动安装。选择即授权联网检查、下载与退出安装。
english.UpdateModeHintUpdateOnExit=Checks at startup, downloads in the background, and installs only on a normal exit with no capture, recording or firmware task. Selecting this authorises network check, download and exit install.
chinesesimplified.SummaryUpdateLabel=软件更新：
english.SummaryUpdateLabel=Software updates: 
chinesesimplified.SummaryUpdateKeep=沿用现有设置（未更改）
english.SummaryUpdateKeep=Keep current settings (unchanged)
chinesesimplified.SummaryUpdateManualOffline=手动检查 · 不联网
english.SummaryUpdateManualOffline=Manual checks · no network
chinesesimplified.SummaryUpdateManualOnline=手动检查 · 仅在点击“立即检查”时联网
english.SummaryUpdateManualOnline=Manual checks · network only when Check now is clicked
chinesesimplified.SummaryUpdateCheckStartup=每次启动时检查 · 授权联网检查
english.SummaryUpdateCheckStartup=Check at startup · network check authorised
chinesesimplified.SummaryUpdateDownloadAsk=自动下载，安装前询问 · 授权联网检查与下载
english.SummaryUpdateDownloadAsk=Download automatically, ask before installing · network check and download authorised
chinesesimplified.SummaryUpdateUpdateOnExit=退出时自动更新 · 授权联网检查、下载与退出安装
english.SummaryUpdateUpdateOnExit=Update automatically on exit · network check, download and exit install authorised
chinesesimplified.UpdateHandoffWriteFailed=无法写入软件更新偏好文件 %1；首次启动将保持原有或默认的更新设置。请在首选项确认。
english.UpdateHandoffWriteFailed=Could not write the software update preference file %1; the first start keeps the existing or default update settings. Confirm them in Preferences.

; ZH: 完成页文案。
; EN: Finished-page copy.
chinesesimplified.FinishedFreshBody=ArrayReader 已安装完成。以后可从开始菜单或桌面快捷方式启动。
english.FinishedFreshBody=ArrayReader has been installed. You can start it later from the Start menu or the desktop shortcut.
; ZH: 未勾选桌面快捷方式时只承诺开始菜单，避免暗示已经创建桌面快捷方式。
; EN: With the desktop shortcut unchecked, promise only the Start menu so no existing desktop shortcut is implied.
chinesesimplified.FinishedFreshBodyStart=ArrayReader 已安装完成。以后可从开始菜单启动。
english.FinishedFreshBodyStart=ArrayReader has been installed. You can start it later from the Start menu.
chinesesimplified.FinishedUpgradeBody=ArrayReader 更新或修复完成。已有的主题、工作区、记录和联网设置已保留。
english.FinishedUpgradeBody=ArrayReader has been updated or repaired. Existing themes, workspace, recordings and network settings were kept.
; ZH: 旧实例关闭、等待与未确认提示（新协议 waiting/exiting/declined + 仅确认旧版才正常关闭）。
; EN: Running-instance close, waiting and unconfirmed prompts (new protocol waiting/exiting/declined + normal close only for confirmed legacy).
chinesesimplified.LegacyClosePrompt=已确认目标安装位置运行的是旧版 ArrayReader（版本不高于 1.3.0）：%1%n%n旧版无法报告采集或录制状态。若正在采集或录制，请先停止并保存。%n%n点击“确定”将请求 Windows 正常关闭旧程序后再安装；点击“取消”退出安装，不改动任何文件。
english.LegacyClosePrompt=The target installation folder is running an older ArrayReader (version 1.3.0 or lower): %1%n%nOlder versions cannot report acquisition or recording state. If it is acquiring or recording data, stop and save first.%n%nClick OK to request Windows to close the old program normally before installing, or Cancel to exit without changing any files.
chinesesimplified.WaitingForCloseStatus=已向 ArrayReader 发出安全退出请求并确认新协议正在处理；正在等待其保存并退出（最长约 45 秒）…
english.WaitingForCloseStatus=Requested ArrayReader to save and close; the new protocol acknowledged and Setup is waiting up to about 45 seconds...
chinesesimplified.CloseDeclined=ArrayReader 拒绝退出：%1。安装已停止，未改动任何文件。请先完成保存或停止采集/录制后再重试。
english.CloseDeclined=ArrayReader declined to close: %1. Setup stopped without changing any files. Finish saving or stop acquisition/recording, then retry.
chinesesimplified.LegacyRetryPrompt=旧版 ArrayReader 未响应正常关闭请求，或仍在运行。请先保存工作，再点击“重试”；点击“取消”退出安装，不改动任何文件。
english.LegacyRetryPrompt=Older ArrayReader did not respond to the normal close request, or is still running. Save your work, then click Retry; click Cancel to exit without changing any files.
chinesesimplified.CloseTimeoutPrompt=ArrayReader 已响应退出请求，但约 45 秒内仍未退出。请先保存工作，再点击“重试”；点击“取消”退出安装，不改动任何文件。
english.CloseTimeoutPrompt=ArrayReader acknowledged the exit request but did not exit within about 45 seconds. Save your work and click Retry; click Cancel to exit without changing any files.
chinesesimplified.UnconfirmedPrompt=ArrayReader 正在目标安装位置运行，但约 8 秒内没有收到新协议回执，且无法确认它是 1.3.0 或更早的旧版（版本未知、不可解析或高于 1.3.0）。为避免误关正在采集、录制或更新中的实例，安装程序不会请求 Windows 关闭它。请先保存并手动退出 ArrayReader，再点击“重试”；点击“取消”退出安装，不改动任何文件。
english.UnconfirmedPrompt=ArrayReader is running from the target installation folder, but no new-protocol acknowledgement arrived within about 8 seconds and it cannot be confirmed as version 1.3.0 or older (version unknown, unreadable, or newer than 1.3.0). To avoid closing an instance that may be acquiring, recording or updating, Setup will not ask Windows to close it. Save your work and exit ArrayReader manually, then click Retry; click Cancel to exit without changing any files.
chinesesimplified.UnconfirmedAbort=ArrayReader 正在运行且身份未确认（约 8 秒内无新协议回执，版本未知、不可解析或高于 1.3.0）；安装已安全停止，未关闭或覆盖任何文件，也未请求 Windows 关闭它。请先保存并手动退出 ArrayReader 后重试。
english.UnconfirmedAbort=ArrayReader is running and its identity is unconfirmed (no new-protocol acknowledgement within about 8 seconds; version unknown, unreadable, or newer than 1.3.0). Setup stopped safely without closing or replacing any files and did not ask Windows to close it. Save your work, exit ArrayReader manually, then retry.
chinesesimplified.CloseFailedTimeout=ArrayReader 仍在运行，安装已停止，未覆盖任何文件。请保存并关闭 ArrayReader，然后重新运行安装程序。
english.CloseFailedTimeout=ArrayReader is still running. Setup stopped without replacing any files. Save your work, close ArrayReader, then run Setup again.
chinesesimplified.InstallCancelledByUser=安装已取消，未改动任何文件。
english.InstallCancelledByUser=Setup was cancelled; no files were changed.
chinesesimplified.SilentInstanceRunning=已确认目标位置运行的是旧版 ArrayReader（版本不高于 1.3.0），静默安装已停止；未请求关闭、未强杀、未覆盖任何文件。请先保存并退出旧版后重试。
english.SilentInstanceRunning=A legacy ArrayReader (version 1.3.0 or lower) is running in the target folder; silent Setup stopped without requesting close, force-killing, or replacing any files. Save your work, exit the old version, then retry.
chinesesimplified.CloseCheckUnavailable=无法检查正在运行的 ArrayReader：%1。安装已停止，未覆盖任何文件。请保存并关闭 ArrayReader 后重试。
english.CloseCheckUnavailable=Could not check for running ArrayReader instances: %1. Setup stopped without replacing any files. Save and close ArrayReader, then retry.
chinesesimplified.CloseCheckException=无法确认正在运行的 ArrayReader 是否占用安装目录：占用检查出现异常。安装已停止，未覆盖任何文件。请保存并手动退出 ArrayReader 后重试，或取消安装。
english.CloseCheckException=Could not confirm whether a running ArrayReader is using the installation folder: the running-instance check failed unexpectedly. Setup stopped without replacing any files. Save your work, exit ArrayReader manually, then retry, or cancel Setup.
chinesesimplified.CloseCheckInconsistent=无法确认正在运行的 ArrayReader 是否占用安装目录：系统返回了不一致的检查结果。安装已停止，未覆盖任何文件。请保存并手动退出 ArrayReader 后重试，或取消安装。
english.CloseCheckInconsistent=Could not confirm whether a running ArrayReader is using the installation folder: Windows returned an inconsistent check result. Setup stopped without replacing any files. Save your work, exit ArrayReader manually, then retry, or cancel Setup.
chinesesimplified.CloseRequestWriteFailed=无法写入关闭请求文件。安装已停止，未覆盖任何文件。请检查用户数据目录权限后重试。
english.CloseRequestWriteFailed=Could not write the close request file. Setup stopped without replacing any files. Check permissions on the user data folder and retry.

[Tasks]
; ZH: 原生任务只作为 [Icons]（desktopicon）与静默 /TASKS=（含 changelanguage）的状态源；不设置 Check 参数，避免在 {app} 初始化前展开。
; EN: Native tasks stay only as the state source for [Icons] (desktopicon) and silent /TASKS= (including changelanguage); no Check parameter is used, so {app} is never expanded before initialization.
; ZH: 交互界面由 [Code] 的原生独立 TNewCheckBox 操作并双向同步任务状态；隐藏的 TasksList 不可操作，不存在重复的可见选项。
; EN: The interactive UI uses native independent TNewCheckBox controls in [Code] synced both ways with task state; the hidden TasksList is not operable, so no duplicate visible options exist.
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "changelanguage"; Description: "{cm:ChangeLanguageTask}"; Flags: unchecked

[Files]
; ZH: 输入是 build_installer.ps1 先用 validate_build_input 校验过的候选目录；向导品牌图不进入此复制清单。
; EN: Input is the candidate folder validated by validate_build_input through build_installer.ps1; wizard artwork never enters this copy list.
Source: "{#ARRAYREADER_INPUT_DIR}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; ZH: 安装形态标记只由安装器写入安装目录；便携 ZIP 与打包候选不含它，客户端据此区分 setup.exe / ZIP 资产。
; EN: The install-form marker is written only by the installer; portable ZIPs and the packaging candidate do not contain it, so the client can select setup.exe or ZIP assets reliably.
Source: "install_form.json"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\ArrayReader"; Filename: "{app}\ArrayReader.exe"; IconFilename: "{app}\ArrayReader.exe"
Name: "{autodesktop}\ArrayReader"; Filename: "{app}\ArrayReader.exe"; IconFilename: "{app}\ArrayReader.exe"; Tasks: desktopicon
; ZH: 快捷方式不带 --lang，临时语言只属于命令行这一次运行。
; EN: The shortcut carries no --lang; a temporary language is only for one command-line run.

[Run]
; ZH: 关闭旧实例后只由本项（用户勾选）启动一次；RestartApplications=no，避免自动重启与 postinstall 重复启动。
; EN: After closing old instances, only this entry (user checkbox) launches the app once; RestartApplications=no prevents automatic restart from duplicating the postinstall launch.
Filename: "{app}\ArrayReader.exe"; Description: "{cm:LaunchApplication}"; Flags: nowait postinstall skipifsilent

[Code]
// ZH: 1.3.0实测反馈01：欢迎页始终显示；所有页面探测都只针对给定目录，且只在向导可用时调用 WizardDirValue。
// EN: 1.3.0 field feedback 01: Welcome always shows; every page probe targets a given folder only, and WizardDirValue is called only when the wizard is available.
// ZH: 升级/修复身份只在 ssInstall 复制前按最终 {app} 冻结；复制后绝不重新探测 EXE。
// EN: Upgrade/repair identity is frozen only at ssInstall from the final {app} before copying; the EXE is never probed again after copy.
// ZH: 旧实例处理：Restart Manager 精确识别占用目标 ArrayReader.exe 的进程；新协议写 request 并等 ack/退出，旧版在交互确认后仅用非强制 RmShutdown 正常关闭；静默模式不关闭旧版、不强杀。
// EN: Running-instance handling: Restart Manager precisely finds processes using the target ArrayReader.exe; the new protocol writes a request and waits for ack/exit, legacy instances get only a non-forced RmShutdown after interactive consent, and silent mode never closes legacy instances or force-kills.
const
  AR_DATA_DIR_SUFFIX = '\ArrayLab\ArrayReader';
  CLOSE_REQUEST_NAME = 'update_close_request.json';
  CLOSE_ACK_NAME = 'update_close_ack.json';
  CLOSE_ACK_PID_PREFIX = 'update_close_ack.';
  CLOSE_ACK_PID_EXT = '.json';
  CLOSE_KIND_REQUEST = 'arrayreader.update.close';
  CLOSE_KIND_ACK = 'arrayreader.update.close.ack';
  CLOSE_POLL_MS = 250;
  CLOSE_RM_RECHECK_EVERY = 1;
  CLOSE_ACK_GRACE_TICKS = 32;
  CLOSE_MAX_WAIT_TICKS = 180;
  CLOSE_LEGACY_TICKS = 80;
  MAX_CLOSE_ATTEMPTS = 6;
  CLOSE_LEGACY_MAJOR = 1;
  CLOSE_LEGACY_MINOR = 3;
  CLOSE_LEGACY_REVISION = 0;
  CLOSE_LEGACY_BUILD = 0;
  CLOSE_VERSION_UNKNOWN = 0;
  CLOSE_VERSION_LEGACY = 1;
  CLOSE_VERSION_NEWER = 2;
  RM_ERROR_SUCCESS = 0;
  RM_ERROR_MORE_DATA = 234;
  RM_ERROR_INVALID_DATA = 13;
  RM_QUERY_EXCEPTION_CODE = 12200;
  RM_QUERY_MAX_ATTEMPTS = 8;
  RM_QUERY_MAX_RECORDS = 4096;
  RM_SESSION_KEY_CHARS = 32;
  RW_MAX_APP_NAME = 255;
  RW_MAX_SVC_NAME = 63;
  CLOSE_OUTCOME_EXITED = 0;
  CLOSE_OUTCOME_DECLINED = 1;
  CLOSE_OUTCOME_CONFIRMED_LEGACY = 2;
  CLOSE_OUTCOME_UNCONFIRMED = 3;
  CLOSE_OUTCOME_TIMEOUT = 4;
  CLOSE_OUTCOME_REQUEST_FAILED = 5;
  CLOSE_OUTCOME_QUERY_FAILED = 6;
  UPDATE_HANDOFF_NAME = 'update_preference_handoff.json';
  UPDATE_HANDOFF_KIND = 'arrayreader.update.preference_handoff';
  UPDATE_HANDOFF_SCHEMA = 1;
  UPDATE_MODE_MANUAL = 0;
  UPDATE_MODE_CHECK_STARTUP = 1;
  UPDATE_MODE_DOWNLOAD_ASK = 2;
  UPDATE_MODE_UPDATE_ON_EXIT = 3;
  UPDATE_EXIT_AUTO_AVAILABLE = {#ARRAYREADER_EXIT_AUTO_AVAILABLE};

type
  TSessionKey = array[1..RM_SESSION_KEY_CHARS + 1] of Char;
  TSystemTimeRec = record
    wYear: WORD;
    wMonth: WORD;
    wDayOfWeek: WORD;
    wDay: WORD;
    wHour: WORD;
    wMinute: WORD;
    wSecond: WORD;
    wMilliseconds: WORD;
  end;
  TFileTimeRec = record
    dwLowDateTime: DWORD;
    dwHighDateTime: DWORD;
  end;
  TRmUniqueProcess = record
    dwProcessId: DWORD;
    ProcessStartTime: TFileTimeRec;
  end;
  TRmProcessInfo = record
    Process: TRmUniqueProcess;
    strAppName: array[1..RW_MAX_APP_NAME + 1] of Char;
    strServiceShortName: array[1..RW_MAX_SVC_NAME + 1] of Char;
    ApplicationType: DWORD;
    AppStatus: DWORD;
    TSSessionId: DWORD;
    bRestartable: BOOL;
  end;
  TProcessIdList = array of DWORD;

// ZH: Restart Manager（Rstrtmgr.dll）用于识别/正常关闭占用目标目录文件的进程；不使用 RmForceShutdown，不按进程名扫描。
// EN: Restart Manager (Rstrtmgr.dll) identifies/normally closes processes using files in the target folder; RmForceShutdown is never used, and processes are never matched by name.
function RmStartSession(var pSessionHandle: DWORD; dwSessionFlags: DWORD; strSessionKey: TSessionKey): DWORD;
external 'RmStartSession@Rstrtmgr.dll stdcall delayload';
function RmRegisterResources(dwSessionHandle: DWORD; hFiles: UINT; rgsFilenames: TArrayOfString; nApplications: UINT; rgApplications: array of TRmUniqueProcess; nServices: UINT; rgsServiceNames: TArrayOfString): DWORD;
external 'RmRegisterResources@Rstrtmgr.dll stdcall delayload';
function RmGetList(dwSessionHandle: DWORD; var pnProcInfoNeeded, pnProcInfo: UINT; rgAffectedApps: array of TRmProcessInfo; lpdwRebootReasons: TProcessIdList): DWORD;
external 'RmGetList@Rstrtmgr.dll stdcall delayload';
function RmShutdown(dwSessionHandle: DWORD; lActionFlags: DWORD; fnStatus: DWORD): DWORD;
external 'RmShutdown@Rstrtmgr.dll stdcall delayload';
function RmEndSession(dwSessionHandle: DWORD): DWORD;
external 'RmEndSession@Rstrtmgr.dll stdcall delayload';
procedure WinGetSystemTime(var lpSystemTime: TSystemTimeRec);
external 'GetSystemTime@kernel32.dll stdcall delayload';

var
  WizardInitialized: Boolean;
  FrozenUpgrade: Boolean;
  UpgradeStateFrozen: Boolean;
  CurrentUpgrade: Boolean;
  LastTasksDestination: String;
  OptionsNote: TNewStaticText;
  OptionsGroupLabel: TNewStaticText;
  DesktopCheck: TNewCheckBox;
  LanguageCheck: TNewCheckBox;
  OptionsPageWidth: Integer;
  OptionsPageHeight: Integer;
  OptionsSafeLeft: Integer;
  OptionsCheckWidth: Integer;
  OptionsGroupTop: Integer;
  OptionsDesktopTop: Integer;
  OptionsLanguageTop: Integer;
  UpdatePage: TWizardPage;
  UpdateScopeNote: TNewStaticText;
  UpdateChangeCheck: TNewCheckBox;
  UpdateKeepNote: TNewStaticText;
  UpdateModeManual: TNewRadioButton;
  UpdateModeCheckStartup: TNewRadioButton;
  UpdateModeDownloadAsk: TNewRadioButton;
  UpdateModeUpdateOnExit: TNewRadioButton;
  UpdateManualNetCheck: TNewCheckBox;
  UpdateModeHint: TNewStaticText;
  UpdatePageWidth: Integer;
  UpdatePageHeight: Integer;
  UpdateSafeLeft: Integer;
  UpdateControlWidth: Integer;
  UpdateExistingAtPage: Boolean;
  UpdatePageInitialized: Boolean;
  UpdateLastDestination: String;
  UpdateModeCode: Integer;
  UpdateManualNetWanted: Boolean;
  UpdateChangeChoice: Boolean;
  FrozenUpdateMode: Integer;
  FrozenUpdateAllowNetwork: Boolean;
  FrozenUpdateWrite: Boolean;
  FrozenUpdateExplicit: Boolean;

function FlagInt(const Value: Boolean): Integer;
begin
  if Value then
    Result := 1
  else
    Result := 0;
end;

function IsAbsoluteDestination(const Dir: String): Boolean;
begin
  // ZH: 只接受绝对路径（盘符或 UNC），避免空/相对路径被当作当前工作目录。
  // EN: Accept only absolute paths (drive letter or UNC) so empty/relative paths never resolve against the current working directory.
  Result := False;
  if Length(Dir) >= 3 then
  begin
    if (Dir[2] = ':') and (Dir[3] = '\') then
      Result := True;
  end;
  if (not Result) and (Length(Dir) >= 2) then
  begin
    if (Dir[1] = '\') and (Dir[2] = '\') then
      Result := True;
  end;
end;

procedure EndRmSession(var SessionHandle: DWORD);
var
  H: DWORD;
begin
  // ZH: 统一结束 Restart Manager 会话并先清零句柄，避免成功空列表、失败、异常或重试路径泄漏/重复结束；结束调用自身异常也不向外抛出。
  // EN: Centralise ending the Restart Manager session and clear the handle first so empty success, failure, exception and retry paths never leak or double-end it; an exception from the end call itself never escapes.
  if SessionHandle <> 0 then
  begin
    H := SessionHandle;
    SessionHandle := 0;
    try
      RmEndSession(H);
    except
      Log('AR: close_check end_session_exception');
    end;
  end;
end;

function CloseCheckMessage(ErrorCode: DWORD): String;
begin
  // ZH: 占用检查失败的用户提示：异常与数据不一致分别说明，其余 API 错误附系统文本；不包含路径或进程信息。
  // EN: User-facing running-instance check failure: exception and inconsistent results get dedicated explanations, other API errors include the system error text; no paths or process details.
  if ErrorCode = RM_QUERY_EXCEPTION_CODE then
    Result := CustomMessage('CloseCheckException')
  else if ErrorCode = RM_ERROR_INVALID_DATA then
    Result := CustomMessage('CloseCheckInconsistent')
  else
    Result := FmtMessage(CustomMessage('CloseCheckUnavailable'), [SysErrorMessage(ErrorCode)]);
end;

function NormalizeDestination(const Dir: String): String;
var
  S: String;
begin
  // ZH: 规范化：去空白、斜杠转反斜杠、去末尾反斜杠（保留盘符根）；保留大小写，比较时用 SameText。
  // EN: Normalize by trimming, converting slashes, stripping trailing backslashes except the drive root; case is preserved and comparisons use SameText.
  S := Trim(Dir);
  StringChangeEx(S, '/', '\', True);
  while (Length(S) > 3) and (S[Length(S)] = '\') do
    S := Copy(S, 1, Length(S) - 1);
  Result := S;
end;

function DirectoryHasInstallation(const Dir: String): Boolean;
var
  Dest: String;
begin
  // ZH: 纯目录判断：拒绝空目录和相对路径；只查看给定目录下的 ArrayReader.exe，不展开 {app}、不读 WizardForm、不写文件。
  // EN: Pure folder check: rejects empty and relative paths; only inspects ArrayReader.exe under the given folder, never expands {app}, reads WizardForm or writes files.
  Result := False;
  Dest := NormalizeDestination(Dir);
  if Dest = '' then Exit;
  if not IsAbsoluteDestination(Dest) then Exit;
  Result := FileExists(AddBackslash(Dest) + 'ArrayReader.exe');
end;

function CurrentWizardDir: String;
begin
  // ZH: 只有 InitializeWizard 完成后才允许读 WizardDirValue；禁止在欢迎页/任务初始化前调用。
  // EN: WizardDirValue is read only after InitializeWizard; it is never called before the welcome/task setup.
  Result := '';
  if not WizardInitialized then Exit;
  Result := NormalizeDestination(WizardDirValue);
end;

procedure ShowPrepareStatus(const Text: String);
begin
  if WizardSilent then Exit;
  WizardForm.PreparingLabel.Caption := Text;
  WizardForm.Update;
end;

function JsonQuote(const Value: String): String;
var
  T: String;
begin
  T := Value;
  StringChangeEx(T, '\', '\\', True);
  StringChangeEx(T, '"', '\"', True);
  Result := '"' + T + '"';
end;

function UtcNowIso: String;
var
  ST: TSystemTimeRec;
begin
  WinGetSystemTime(ST);
  Result := Format('%.4d-%.2d-%.2dT%.2d:%.2d:%.2dZ', [ST.wYear, ST.wMonth, ST.wDay, ST.wHour, ST.wMinute, ST.wSecond]);
end;

function MakeNonce(const TargetDir: String): String;
var
  Seed: String;
begin
  Seed := GetDateTimeString('yyyymmddhhnnss', '', '') + '|' + TargetDir + '|' + IntToStr(Random(1000000000));
  Result := Copy(GetSHA256OfUnicodeString(Seed), 1, 24);
end;

function BuildCloseRequestJson(const TargetDir, Nonce, RequestedUtc: String; var Pids: TProcessIdList): String;
var
  I: Integer;
  PrimaryPid: DWORD;
  PidList: String;
begin
  // ZH: requested_utc 由调用方生成一次并传入，写请求与 ack 时间校验使用同一值；多 PID 全列表。
  // EN: requested_utc is generated once by the caller and passed in, so the request and ack time checks use the same value; all target PIDs are listed.
  PrimaryPid := 0;
  PidList := '';
  for I := 0 to GetArrayLength(Pids) - 1 do
  begin
    if I = 0 then
      PrimaryPid := Pids[I];
    if I > 0 then
      PidList := PidList + ',';
    PidList := PidList + IntToStr(Pids[I]);
  end;
  Result := '{"schema":1,"kind":"' + CLOSE_KIND_REQUEST + '",' +
            '"target_app_dir":' + JsonQuote(TargetDir) + ',' +
            '"pid":' + IntToStr(PrimaryPid) + ',' +
            '"pids":[' + PidList + '],' +
            '"nonce":"' + Nonce + '",' +
            '"requested_utc":"' + RequestedUtc + '"}';
end;

function WriteRequestFile(const RequestPath, TargetDir, Nonce, RequestedUtc: String; var Pids: TProcessIdList): Boolean;
var
  Lines: TArrayOfString;
begin
  SetArrayLength(Lines, 1);
  Lines[0] := BuildCloseRequestJson(TargetDir, Nonce, RequestedUtc, Pids);
  Result := SaveStringsToUTF8FileWithoutBOM(RequestPath, Lines, False);
end;

function PerPidAckPath(const DataDir: String; Pid: Integer): String;
begin
  Result := AddBackslash(DataDir) + CLOSE_ACK_PID_PREFIX + IntToStr(Pid) + CLOSE_ACK_PID_EXT;
end;

function CleanupCloseFiles(var Pids: TProcessIdList): Boolean;
var
  DataDir: String;
  I: Integer;
begin
  // ZH: 清理本次请求、共享 ack 及每个目标 PID 的 per-PID ack；不删除无关文件。
  // EN: Remove this request, the shared ack and each target PID's per-PID ack; unrelated files are never touched.
  DataDir := ExpandConstant('{localappdata}' + AR_DATA_DIR_SUFFIX);
  DeleteFile(AddBackslash(DataDir) + CLOSE_REQUEST_NAME);
  DeleteFile(AddBackslash(DataDir) + CLOSE_ACK_NAME);
  for I := 0 to GetArrayLength(Pids) - 1 do
    DeleteFile(PerPidAckPath(DataDir, Pids[I]));
  Result := True;
end;

function IsJsonSpace(const Ch: Char): Boolean;
begin
  Result := (Ch = ' ') or (Ch = #9) or (Ch = #13) or (Ch = #10);
end;

function Hex4Value(const S: String; Start: Integer): Integer;
var
  I, D: Integer;
  Ch: Char;
begin
  // ZH: 解析 JSON 的 \uXXXX 转义（app 侧若使用 ensure_ascii=True 也能匹配中文目录）。
  // EN: Decode JSON \uXXXX escapes so a Chinese folder still matches when the app writes with ensure_ascii=True.
  Result := 0;
  if Start + 3 > Length(S) then
  begin
    Result := -1;
    Exit;
  end;
  for I := Start to Start + 3 do
  begin
    Ch := S[I];
    if (Ch >= '0') and (Ch <= '9') then
      D := Ord(Ch) - Ord('0')
    else if (Ch >= 'a') and (Ch <= 'f') then
      D := Ord(Ch) - Ord('a') + 10
    else if (Ch >= 'A') and (Ch <= 'F') then
      D := Ord(Ch) - Ord('A') + 10
    else
    begin
      Result := -1;
      Exit;
    end;
    Result := (Result * 16) + D;
  end;
end;

function JsonStringField(const Json, Key: String; var Value: String): Boolean;
var
  Pattern: String;
  P, I, N, D: Integer;
  Ch: Char;
  Escaped: Boolean;
begin
  Result := False;
  Value := '';
  Pattern := '"' + Key + '"';
  P := Pos(Pattern, Json);
  if P = 0 then Exit;
  I := P + Length(Pattern);
  N := Length(Json);
  while (I <= N) and IsJsonSpace(Json[I]) do I := I + 1;
  if (I > N) or (Json[I] <> ':') then Exit;
  I := I + 1;
  while (I <= N) and IsJsonSpace(Json[I]) do I := I + 1;
  if (I > N) or (Json[I] <> '"') then Exit;
  I := I + 1;
  Escaped := False;
  while I <= N do
  begin
    Ch := Json[I];
    if Escaped then
    begin
      if Ch = 'n' then Value := Value + #10
      else if Ch = 'r' then Value := Value + #13
      else if Ch = 't' then Value := Value + #9
      else if Ch = 'u' then
      begin
        if I + 4 <= N then
        begin
          D := Hex4Value(Json, I + 1);
          if D >= 0 then
          begin
            Value := Value + Chr(D);
            I := I + 4;
          end;
        end;
      end
      else Value := Value + Ch;
      Escaped := False;
    end
    else if Ch = '\' then
      Escaped := True
    else if Ch = '"' then
    begin
      Result := True;
      Exit;
    end
    else
      Value := Value + Ch;
    I := I + 1;
  end;
end;

function ReadTextFile(const FilePath: String; var Text: String): Boolean;
var
  Lines: TArrayOfString;
  I: Integer;
begin
  Text := '';
  Result := LoadStringsFromFile(FilePath, Lines);
  if not Result then Exit;
  for I := 0 to GetArrayLength(Lines) - 1 do
    Text := Text + Lines[I] + #10;
end;

function FileRoundNonceMatches(const FilePath, RoundNonce: String): Boolean;
var
  Text, FileNonce: String;
begin
  Result := False;
  if RoundNonce = '' then Exit;
  if not ReadTextFile(FilePath, Text) then Exit;
  if not JsonStringField(Text, 'nonce', FileNonce) then Exit;
  Result := (FileNonce = RoundNonce);
end;

function CleanupCloseRound(var Pids: TProcessIdList; const RoundNonce: String): Boolean;
var
  DataDir, P: String;
  I: Integer;
begin
  // ZH: 结束/中止/重试清理按本轮 nonce 限定：只删除属于本轮请求/共享回执/目标 per-PID 回执的文件，不同 nonce 的新请求或新回执保留。
  // EN: End/abort/retry cleanup is scoped to this round nonce: only request/shared/target per-PID ack files belonging to this round are removed; files of a different nonce (a new request/ack) are preserved.
  DataDir := ExpandConstant('{localappdata}' + AR_DATA_DIR_SUFFIX);
  P := AddBackslash(DataDir) + CLOSE_REQUEST_NAME;
  if FileRoundNonceMatches(P, RoundNonce) then DeleteFile(P);
  P := AddBackslash(DataDir) + CLOSE_ACK_NAME;
  if FileRoundNonceMatches(P, RoundNonce) then DeleteFile(P);
  for I := 0 to GetArrayLength(Pids) - 1 do
  begin
    P := PerPidAckPath(DataDir, Pids[I]);
    if FileRoundNonceMatches(P, RoundNonce) then DeleteFile(P);
  end;
  Result := True;
end;

function JsonIntField(const Json, Key: String; var Value: Integer): Boolean;
var
  Pattern: String;
  P, I, N, Digits: Integer;
  Negative: Boolean;
begin
  Result := False;
  Value := 0;
  Pattern := '"' + Key + '"';
  P := Pos(Pattern, Json);
  if P = 0 then Exit;
  I := P + Length(Pattern);
  N := Length(Json);
  while (I <= N) and IsJsonSpace(Json[I]) do I := I + 1;
  if (I > N) or (Json[I] <> ':') then Exit;
  I := I + 1;
  while (I <= N) and IsJsonSpace(Json[I]) do I := I + 1;
  Negative := False;
  if (I <= N) and (Json[I] = '-') then
  begin
    Negative := True;
    I := I + 1;
  end;
  Digits := 0;
  while (I <= N) and (Json[I] >= '0') and (Json[I] <= '9') do
  begin
    Value := (Value * 10) + (Ord(Json[I]) - Ord('0'));
    Digits := Digits + 1;
    I := I + 1;
  end;
  if Digits = 0 then
  begin
    Value := 0;
    Exit;
  end;
  if Negative then Value := -Value;
  Result := True;
end;

function IsUtcZTimestamp(const S: String): Boolean;
var
  I: Integer;
  Ch: Char;
begin
  // ZH: ack/request 时间戳严格为 YYYY-MM-DDTHH:MM:SSZ（UTC、秒精度、固定长度，可按字符串比较先后）。
  // EN: Ack/request timestamps must be YYYY-MM-DDTHH:MM:SSZ (UTC, second precision, fixed length, so string order compares time).
  Result := False;
  if Length(S) <> 20 then Exit;
  if (S[5] <> '-') or (S[8] <> '-') or (S[11] <> 'T') or (S[14] <> ':') or (S[17] <> ':') or (S[20] <> 'Z') then Exit;
  for I := 1 to 19 do
  begin
    if (I = 5) or (I = 8) or (I = 11) or (I = 14) or (I = 17) then Continue;
    Ch := S[I];
    if (Ch < '0') or (Ch > '9') then Exit;
  end;
  Result := True;
end;

function IsAllowedDeclineReason(const Reason: String): Boolean;
begin
  Result := (Reason = 'recording') or (Reason = 'device_busy') or (Reason = 'save_failed') or
            (Reason = 'user_cancelled') or (Reason = 'capture_active') or (Reason = 'firmware_busy') or
            (Reason = 'target_changed') or (Reason = 'timeout');
end;

function ValidateAckText(const AckText, TargetDir, Nonce, RequestedUtc: String; var AckPid: Integer; var AckStatus, AckReason: String): Boolean;
var
  AckKind, AckNonce, AckDir, AckAcked: String;
  SchemaValue: Integer;
begin
  // ZH: 严格校验 ack 的 schema/kind/nonce/规范化目录/status/reason/acked_utc；PID 由调用方与目标 PID 匹配。
  // EN: Strictly validate ack schema/kind/nonce/normalized folder/status/reason/acked_utc; the caller matches PID against a target PID.
  Result := False;
  AckPid := 0;
  AckStatus := '';
  AckReason := '';
  if not IsUtcZTimestamp(RequestedUtc) then Exit;
  if not JsonIntField(AckText, 'schema', SchemaValue) or (SchemaValue <> 1) then Exit;
  if not JsonStringField(AckText, 'kind', AckKind) or (AckKind <> CLOSE_KIND_ACK) then Exit;
  if not JsonStringField(AckText, 'nonce', AckNonce) or (AckNonce <> Nonce) then Exit;
  if not JsonStringField(AckText, 'target_app_dir', AckDir) then Exit;
  if not SameText(NormalizeDestination(AckDir), TargetDir) then Exit;
  if not JsonIntField(AckText, 'pid', AckPid) or (AckPid <= 0) then Exit;
  if not JsonStringField(AckText, 'status', AckStatus) then Exit;
  if (AckStatus <> 'waiting') and (AckStatus <> 'exiting') and (AckStatus <> 'declined') then Exit;
  AckReason := '';
  if JsonStringField(AckText, 'reason', AckReason) then
  begin
    if AckStatus = 'declined' then
    begin
      if not IsAllowedDeclineReason(AckReason) then Exit;
    end
    else if AckReason <> '' then Exit;
  end
  else
  begin
    if AckStatus = 'declined' then Exit;
  end;
  if not JsonStringField(AckText, 'acked_utc', AckAcked) then Exit;
  if not IsUtcZTimestamp(AckAcked) then Exit;
  if AckAcked < RequestedUtc then Exit;
  Result := True;
end;

function TargetLegacyVersionState(const TargetDir: String): Integer;
var
  Major, Minor, Revision, Build: Word;
  Packed, LegacyMax: Int64;
  ExePath: String;
begin
  // ZH: 只有目标 EXE 文件版本可解析、主版本>0 且 <=1.3.0 才确认旧版；缺失/0/不可解析/更高版本返回 unknown/newer，不得走旧版关闭。
  // EN: Only a readable target EXE file version with major>0 and <=1.3.0 is confirmed legacy; missing/zero/unreadable/higher versions return unknown/newer and never take the legacy-close path.
  Result := CLOSE_VERSION_UNKNOWN;
  ExePath := AddBackslash(TargetDir) + 'ArrayReader.exe';
  if not FileExists(ExePath) then Exit;
  if not GetVersionComponents(ExePath, Major, Minor, Revision, Build) then Exit;
  if Major = 0 then Exit;
  Packed := PackVersionComponents(Major, Minor, Revision, Build);
  LegacyMax := PackVersionComponents(CLOSE_LEGACY_MAJOR, CLOSE_LEGACY_MINOR, CLOSE_LEGACY_REVISION, CLOSE_LEGACY_BUILD);
  if ComparePackedVersion(Packed, LegacyMax) <= 0 then
    Result := CLOSE_VERSION_LEGACY
  else
    Result := CLOSE_VERSION_NEWER;
end;

function QueryTargetProcesses(const TargetDir: String; var Pids: TProcessIdList; var SessionHandle: DWORD; var ErrorCode: DWORD): Boolean;
var
  SessionKey: TSessionKey;
  Files: TArrayOfString;
  Apps: array of TRmUniqueProcess;
  Services: TArrayOfString;
  AppList: array of TRmProcessInfo;
  Reasons: TProcessIdList;
  Needed, Have, Allocated, Attempts: UINT;
  I: Integer;
  Rc: DWORD;
begin
  // ZH: 仅注册目标目录的 ArrayReader.exe：Restart Manager 只返回占用该 EXE 的进程，天然限定同一用户、同一目标目录，不影响便携版/其他路径。
  // EN: Register only the target folder's ArrayReader.exe: Restart Manager returns processes using that EXE, scoped to the same user and target folder and never touching portable/other paths.
  // ZH: 会话所有权：成功且无占用、失败或异常时由本函数结束会话并把 SessionHandle 置 0；成功且有占用时保留会话句柄，供 PrepareToInstall 仅在 confirmed legacy 时执行非强制 RmShutdown，所有调用方必须在所有返回路径结束它。
  // EN: Session ownership: on empty success, failure or exception this function ends the session and sets SessionHandle to 0; on non-empty success it leaves the session open for PrepareToInstall's non-forced legacy RmShutdown only, and every caller must end it on all return paths.
  Result := False;
  SessionHandle := 0;
  ErrorCode := 0;
  SetArrayLength(Pids, 0);
  if not IsAbsoluteDestination(TargetDir) then Exit;
  if not FileExists(AddBackslash(TargetDir) + 'ArrayReader.exe') then
  begin
    Result := True;
    Exit;
  end;
  SessionKey[RM_SESSION_KEY_CHARS + 1] := #0;
  try
    Rc := RmStartSession(SessionHandle, 0, SessionKey);
    if Rc <> RM_ERROR_SUCCESS then
    begin
      ErrorCode := Rc;
      SessionHandle := 0;
      Log('AR: close_check start_failed rc=' + IntToStr(Rc));
      Exit;
    end;
    SetArrayLength(Files, 1);
    Files[0] := AddBackslash(TargetDir) + 'ArrayReader.exe';
    Rc := RmRegisterResources(SessionHandle, 1, Files, 0, Apps, 0, Services);
    if Rc <> RM_ERROR_SUCCESS then
    begin
      ErrorCode := Rc;
      EndRmSession(SessionHandle);
      Log('AR: close_check register_failed rc=' + IntToStr(Rc));
      Exit;
    end;
    // ZH: RmGetList 的 Needed 是所需数量、Have 是实际填充数量；只在 ERROR_MORE_DATA 时按 Needed 扩容并有限次重试，成功时只使用实际填充的 Have 与有符号下标写入。
    // EN: In RmGetList, Needed is the required count and Have is the actual filled count; grow only on ERROR_MORE_DATA up to a bounded number of retries, then use only the actual filled Have and signed indices.
    Allocated := 1;
    Needed := 0;
    Have := 0;
    Attempts := 0;
    Rc := RM_ERROR_MORE_DATA;
    while Rc = RM_ERROR_MORE_DATA do
    begin
      Attempts := Attempts + 1;
      if Attempts > RM_QUERY_MAX_ATTEMPTS then
      begin
        ErrorCode := RM_ERROR_MORE_DATA;
        EndRmSession(SessionHandle);
        Log('AR: close_check retry_limit rc=' + IntToStr(Rc));
        Exit;
      end;
      Have := Allocated;
      SetArrayLength(AppList, Allocated);
      SetArrayLength(Reasons, Allocated);
      Needed := 0;
      Rc := RmGetList(SessionHandle, Needed, Have, AppList, Reasons);
      if Rc = RM_ERROR_MORE_DATA then
      begin
        if (Needed = 0) or (Needed > RM_QUERY_MAX_RECORDS) then
        begin
          ErrorCode := RM_ERROR_INVALID_DATA;
          EndRmSession(SessionHandle);
          Log('AR: close_check inconsistent rc=' + IntToStr(Rc));
          Exit;
        end;
        if Needed > Allocated then
          Allocated := Needed;
      end;
    end;
    if Rc <> RM_ERROR_SUCCESS then
    begin
      ErrorCode := Rc;
      EndRmSession(SessionHandle);
      Log('AR: close_check failed rc=' + IntToStr(Rc));
      Exit;
    end;
    if Have > Allocated then
    begin
      ErrorCode := RM_ERROR_INVALID_DATA;
      EndRmSession(SessionHandle);
      Log('AR: close_check inconsistent rc=' + IntToStr(RM_ERROR_INVALID_DATA));
      Exit;
    end;
    SetArrayLength(Pids, Have);
    I := 0;
    while I < GetArrayLength(Pids) do
    begin
      Pids[I] := AppList[I].Process.dwProcessId;
      I := I + 1;
    end;
    if Have = 0 then
      EndRmSession(SessionHandle);
    Result := True;
  except
    ErrorCode := RM_QUERY_EXCEPTION_CODE;
    EndRmSession(SessionHandle);
    Log('AR: close_check exception');
    Result := False;
  end;
end;

function TargetProcessCount(const TargetDir: String; var ErrorCode: DWORD): Integer;
var
  Pids: TProcessIdList;
  SessionHandle: DWORD;
  Ok: Boolean;
begin
  // ZH: 用新的 Restart Manager 会话核实目标 EXE 是否仍被占用；0=已退出/不存在，-1=查询失败。查询函数在空列表/失败/异常时已结束会话，这里再兜底关闭非空成功或异常逃逸留下的句柄。
  // EN: Verify with a fresh Restart Manager session whether the target EXE is still in use; 0=clear/absent, -1=query failed. QueryTargetProcesses ends empty/failure/exception sessions itself; this also closes any handle left by non-empty success or an escaped exception.
  ErrorCode := 0;
  Result := -1;
  Ok := QueryTargetProcesses(TargetDir, Pids, SessionHandle, ErrorCode);
  EndRmSession(SessionHandle);
  if not Ok then Exit;
  Result := GetArrayLength(Pids);
end;

function WaitTargetClear(const TargetDir: String; MaxTicks, RecheckEvery: Integer; var ErrorCode: DWORD): Boolean;
var
  I, Count: Integer;
begin
  Result := False;
  ErrorCode := 0;
  for I := 1 to MaxTicks do
  begin
    if (I = 1) or ((I mod RecheckEvery) = 0) then
    begin
      Count := TargetProcessCount(TargetDir, ErrorCode);
      if Count = 0 then
      begin
        Result := True;
        Exit;
      end;
      if Count < 0 then Exit;
    end;
    Sleep(CLOSE_POLL_MS);
  end;
  Result := TargetProcessCount(TargetDir, ErrorCode) = 0;
end;

procedure TryCloseViaProtocol(const TargetDir, Nonce, RequestedUtc: String; var Pids: TProcessIdList; var Outcome: Integer; var Detail: String; var ErrorCode: DWORD);
var
  DataDir, RequestPath, AckPath, PerPidPath, AckText, AckSource, AckStatus, AckReason: String;
  AckPid, Tick, Count, I, Pid, VersionState: Integer;
  SeenWaiting, SeenExiting, SeenProtocol: Boolean;
begin
  // ZH: 写 update_close_request.json 并等待：250ms 轮询所有目标 PID 的 per-PID ack（共享 ack 仅回退且 pid 必须匹配）与 Restart Manager。
  // EN: Write update_close_request.json and wait: poll every target PID's per-PID ack (shared ack is fallback only with matching pid) and Restart Manager every 250ms.
  // ZH: waiting/exiting 确认新协议并有界等待至 45s（180 ticks），exiting 仍需 RM 确认真退出；declined 立即中止；仅 8s 无任何 waiting/exiting 才按目标 EXE 文件版本判定 legacy，未知/不可解析/>1.3.0 返回 UNCONFIRMED。
  // EN: waiting/exiting confirm the new protocol and bound the wait to 45s (180 ticks); exiting still needs Restart Manager to confirm real exit; declined aborts immediately. Only with no waiting/exiting by 8s is the target EXE file version consulted; unknown/unreadable/>1.3.0 returns UNCONFIRMED.
  Outcome := CLOSE_OUTCOME_UNCONFIRMED;
  Detail := '';
  ErrorCode := 0;
  DataDir := ExpandConstant('{localappdata}' + AR_DATA_DIR_SUFFIX);
  RequestPath := AddBackslash(DataDir) + CLOSE_REQUEST_NAME;
  AckPath := AddBackslash(DataDir) + CLOSE_ACK_NAME;
  if not ForceDirectories(DataDir) then
  begin
    Outcome := CLOSE_OUTCOME_REQUEST_FAILED;
    Exit;
  end;
  CleanupCloseFiles(Pids);
  if not WriteRequestFile(RequestPath, TargetDir, Nonce, RequestedUtc, Pids) then
  begin
    CleanupCloseFiles(Pids);
    Outcome := CLOSE_OUTCOME_REQUEST_FAILED;
    Exit;
  end;
  Log('AR: close_request written');
  SeenWaiting := False;
  SeenExiting := False;
  SeenProtocol := False;
  for Tick := 1 to CLOSE_MAX_WAIT_TICKS do
  begin
    // ZH: 优先读取每个目标 PID 的 per-PID ack；只有它不存在/无效时才回退共享 ack，且 ack.pid 必须等于该目标 PID。
    // EN: Prefer each target PID's per-PID ack; fall back to the shared ack only when it is absent/invalid, and ack.pid must equal that target PID.
    for I := 0 to GetArrayLength(Pids) - 1 do
    begin
      Pid := Pids[I];
      AckSource := '';
      AckStatus := '';
      AckReason := '';
      AckPid := 0;
      AckText := '';
      PerPidPath := PerPidAckPath(DataDir, Pid);
      if ReadTextFile(PerPidPath, AckText) and
         ValidateAckText(AckText, TargetDir, Nonce, RequestedUtc, AckPid, AckStatus, AckReason) and
         (AckPid = Pid) then
        AckSource := 'per-pid'
      else
      begin
        AckText := '';
        if ReadTextFile(AckPath, AckText) and
           ValidateAckText(AckText, TargetDir, Nonce, RequestedUtc, AckPid, AckStatus, AckReason) and
           (AckPid = Pid) then
          AckSource := 'shared';
      end;
      if AckSource <> '' then
      begin
        if AckStatus = 'declined' then
        begin
          Log('AR: close_ack status=declined src=' + AckSource);
          CleanupCloseRound(Pids, Nonce);
          Outcome := CLOSE_OUTCOME_DECLINED;
          Detail := AckReason;
          Exit;
        end
        else if AckStatus = 'waiting' then
        begin
          SeenProtocol := True;
          if not SeenWaiting then
          begin
            SeenWaiting := True;
            Log('AR: close_ack status=waiting src=' + AckSource);
          end;
        end
        else if AckStatus = 'exiting' then
        begin
          SeenProtocol := True;
          if not SeenExiting then
          begin
            SeenExiting := True;
            Log('AR: close_ack status=exiting src=' + AckSource);
          end;
        end;
      end;
    end;
    if (Tick mod CLOSE_RM_RECHECK_EVERY) = 0 then
    begin
      Count := TargetProcessCount(TargetDir, ErrorCode);
      if Count = 0 then
      begin
        Log('AR: close_wait result=exited');
        CleanupCloseRound(Pids, Nonce);
        Outcome := CLOSE_OUTCOME_EXITED;
        Exit;
      end;
      if Count < 0 then
      begin
        Log('AR: close_wait result=query_failed');
        CleanupCloseRound(Pids, Nonce);
        Outcome := CLOSE_OUTCOME_QUERY_FAILED;
        Exit;
      end;
    end;
    if (not SeenProtocol) and (Tick >= CLOSE_ACK_GRACE_TICKS) then
    begin
      VersionState := TargetLegacyVersionState(TargetDir);
      CleanupCloseRound(Pids, Nonce);
      if VersionState = CLOSE_VERSION_LEGACY then
      begin
        Log('AR: legacy_version state=confirmed');
        Outcome := CLOSE_OUTCOME_CONFIRMED_LEGACY;
      end
      else
      begin
        if VersionState = CLOSE_VERSION_NEWER then
          Log('AR: legacy_version state=newer')
        else
          Log('AR: legacy_version state=unknown');
        Outcome := CLOSE_OUTCOME_UNCONFIRMED;
      end;
      Exit;
    end;
    Sleep(CLOSE_POLL_MS);
  end;
  CleanupCloseRound(Pids, Nonce);
  if SeenProtocol then
  begin
    Log('AR: close_wait result=timeout');
    Outcome := CLOSE_OUTCOME_TIMEOUT;
  end
  else
  begin
    Log('AR: close_ack status=none');
    Outcome := CLOSE_OUTCOME_UNCONFIRMED;
  end;
end;

// ---------------------------------------------------------------------------
// 软件更新偏好页与一次性交接（工作台05） | Software update preference page and one-shot handoff (workbench 05)
// ---------------------------------------------------------------------------
// ZH: 仅使用原生 TNewRadioButton/TNewCheckBox/TNewStaticText；更新偏好与联网授权分开求值，第四档默认禁用。
// EN: Uses only native TNewRadioButton/TNewCheckBox/TNewStaticText controls; policy and network consent are evaluated separately, and mode 4 is disabled by default.
function JsonBool(const Value: Boolean): String;
begin
  if Value then
    Result := 'true'
  else
    Result := 'false';
end;

function UpdateModeId(const Mode: Integer): String;
begin
  if Mode = UPDATE_MODE_CHECK_STARTUP then
    Result := 'check_startup'
  else if Mode = UPDATE_MODE_DOWNLOAD_ASK then
    Result := 'download_ask'
  else if Mode = UPDATE_MODE_UPDATE_ON_EXIT then
    Result := 'update_on_exit'
  else
    Result := 'manual';
end;

function BuildUpdatePreferenceHandoffJson(const Mode: Integer; const AllowNetwork: Boolean; const CreatedUtc: String): String;
begin
  // ZH: 只允许白名单字段；不写源、URL、命令、密钥或任意安装参数。
  // EN: Whitelisted fields only; never writes sources, URLs, commands, secrets or arbitrary installer parameters.
  Result := '{"schema":1,"kind":"' + UPDATE_HANDOFF_KIND + '",' +
            '"mode":"' + UpdateModeId(Mode) + '",' +
            '"allow_network":' + JsonBool(AllowNetwork) + ',' +
            '"explicit":true,"one_shot":true,' +
            '"created_utc":"' + CreatedUtc + '"}';
end;

function WriteUpdatePreferenceHandoff(const DataDir: String; const Mode: Integer; const AllowNetwork: Boolean): Boolean;
var
  FinalPath, TmpPath: String;
  Lines: TArrayOfString;
begin
  Result := False;
  FinalPath := AddBackslash(DataDir) + UPDATE_HANDOFF_NAME;
  TmpPath := FinalPath + '.tmp';
  SetArrayLength(Lines, 1);
  Lines[0] := BuildUpdatePreferenceHandoffJson(Mode, AllowNetwork, UtcNowIso());
  if not ForceDirectories(DataDir) then Exit;
  if not SaveStringsToUTF8FileWithoutBOM(TmpPath, Lines, False) then
  begin
    DeleteFile(TmpPath);
    Exit;
  end;
  if not RenameFile(TmpPath, FinalPath) then
  begin
    // ZH: 若目标文件系统不覆盖已存在目标，则仅在旧交接文件存在时替换，避免留下半写文件。
    // EN: If the target filesystem does not overwrite an existing destination, replace only when an old handoff exists, never leaving a partial file.
    if FileExists(FinalPath) then
    begin
      DeleteFile(FinalPath);
      if not RenameFile(TmpPath, FinalPath) then
      begin
        DeleteFile(TmpPath);
        Exit;
      end;
    end
    else
    begin
      DeleteFile(TmpPath);
      Exit;
    end;
  end;
  Result := FileExists(FinalPath);
end;

function UpdateSummaryText(const UpgradeNow: Boolean): String;
begin
  // ZH: 摘要与页面使用同一状态：升级未勾选“更改更新方式”显示沿用；其余显示最终档位与联网状态。
  // EN: Summary and page share one state: an unchanged upgrade shows Keep; otherwise the final mode and network state are shown.
  if UpgradeNow and (not UpdateChangeChoice) then
    Result := CustomMessage('SummaryUpdateKeep')
  else if UpdateModeCode = UPDATE_MODE_CHECK_STARTUP then
    Result := CustomMessage('SummaryUpdateCheckStartup')
  else if UpdateModeCode = UPDATE_MODE_DOWNLOAD_ASK then
    Result := CustomMessage('SummaryUpdateDownloadAsk')
  else if (UpdateModeCode = UPDATE_MODE_UPDATE_ON_EXIT) and (UPDATE_EXIT_AUTO_AVAILABLE = 1) then
    Result := CustomMessage('SummaryUpdateUpdateOnExit')
  else if UpdateModeCode = UPDATE_MODE_UPDATE_ON_EXIT then
    Result := CustomMessage('SummaryUpdateDownloadAsk')
  else if UpdateManualNetWanted then
    Result := CustomMessage('SummaryUpdateManualOnline')
  else
    Result := CustomMessage('SummaryUpdateManualOffline');
end;

function UpdateModeHintText(const Mode: Integer; const ManualNet: Boolean): String;
begin
  // ZH: 自动档选择即说明并授权对应联网行为；手动档只有勾选“仅检查时联网”才授权点击检查。
  // EN: Automatic modes explain and authorise their network behaviour on selection; manual authorises Check now only when its network box is ticked.
  if Mode = UPDATE_MODE_CHECK_STARTUP then
    Result := CustomMessage('UpdateModeHintCheckStartup')
  else if Mode = UPDATE_MODE_DOWNLOAD_ASK then
    Result := CustomMessage('UpdateModeHintDownloadAsk')
  else if (Mode = UPDATE_MODE_UPDATE_ON_EXIT) and (UPDATE_EXIT_AUTO_AVAILABLE = 1) then
    Result := CustomMessage('UpdateModeHintUpdateOnExit')
  else if Mode = UPDATE_MODE_UPDATE_ON_EXIT then
    Result := CustomMessage('UpdateModeHintDownloadAsk')
  else if ManualNet then
    Result := CustomMessage('UpdateModeHintManualOnline')
  else
    Result := CustomMessage('UpdateModeHintManualOffline');
end;

function ComputeUpdateLayout(const Compact: Boolean): Boolean;
var
  Y, Gap, TextGap, CheckH, BottomMargin: Integer;
begin
  // ZH: 按 DPI 计算安全边距与控件矩形；说明使用原生 AdjustHeight 自动换行，不重叠、不越界。
  // EN: Compute DPI-safe margins and control rectangles; notes use native AdjustHeight wrapping with no overlap or overflow.
  UpdatePageWidth := UpdatePage.SurfaceWidth;
  UpdatePageHeight := UpdatePage.SurfaceHeight;
  UpdateSafeLeft := ScaleX(4);
  UpdateControlWidth := UpdatePageWidth - (UpdateSafeLeft * 2);
  if UpdateControlWidth < ScaleX(120) then
    UpdateControlWidth := UpdatePageWidth;
  CheckH := ScaleY(17);
  if Compact then
  begin
    Gap := ScaleY(2);
    TextGap := ScaleY(4);
  end
  else
  begin
    Gap := ScaleY(4);
    TextGap := ScaleY(6);
  end;
  UpdateKeepNote.Left := UpdateSafeLeft;
  UpdateKeepNote.Width := UpdateControlWidth;
  UpdateScopeNote.Left := UpdateSafeLeft;
  UpdateScopeNote.Width := UpdateControlWidth;
  UpdateModeHint.Left := UpdateSafeLeft;
  UpdateModeHint.Width := UpdateControlWidth;
  Y := 0;
  if UpdateExistingAtPage then
  begin
    UpdateChangeCheck.Left := UpdateSafeLeft;
    UpdateChangeCheck.Width := UpdateControlWidth;
    UpdateChangeCheck.Height := CheckH;
    UpdateChangeCheck.Top := Y;
    Y := Y + CheckH + Gap;
    if UpdateKeepNote.Visible then
    begin
      UpdateKeepNote.Top := Y;
      UpdateKeepNote.AdjustHeight;
      Y := Y + UpdateKeepNote.Height + TextGap;
    end;
  end;
  UpdateScopeNote.Top := Y;
  UpdateScopeNote.AdjustHeight;
  Y := Y + UpdateScopeNote.Height + TextGap;
  UpdateModeManual.Left := UpdateSafeLeft;
  UpdateModeManual.Width := UpdateControlWidth;
  UpdateModeManual.Height := CheckH;
  UpdateModeManual.Top := Y;
  Y := Y + CheckH + Gap;
  UpdateModeCheckStartup.Left := UpdateSafeLeft;
  UpdateModeCheckStartup.Width := UpdateControlWidth;
  UpdateModeCheckStartup.Height := CheckH;
  UpdateModeCheckStartup.Top := Y;
  Y := Y + CheckH + Gap;
  UpdateModeDownloadAsk.Left := UpdateSafeLeft;
  UpdateModeDownloadAsk.Width := UpdateControlWidth;
  UpdateModeDownloadAsk.Height := CheckH;
  UpdateModeDownloadAsk.Top := Y;
  Y := Y + CheckH + Gap;
  UpdateModeUpdateOnExit.Left := UpdateSafeLeft;
  UpdateModeUpdateOnExit.Width := UpdateControlWidth;
  UpdateModeUpdateOnExit.Height := CheckH;
  UpdateModeUpdateOnExit.Top := Y;
  Y := Y + CheckH;
  if UpdateManualNetCheck.Visible then
  begin
    Y := Y + Gap;
    UpdateManualNetCheck.Left := UpdateSafeLeft;
    UpdateManualNetCheck.Width := UpdateControlWidth;
    UpdateManualNetCheck.Height := CheckH;
    UpdateManualNetCheck.Top := Y;
    Y := Y + CheckH;
  end;
  if UpdateModeHint.Visible then
  begin
    Y := Y + TextGap;
    UpdateModeHint.Top := Y;
    UpdateModeHint.AdjustHeight;
    Y := Y + UpdateModeHint.Height;
  end;
  BottomMargin := ScaleY(8);
  Result := (Y + BottomMargin <= UpdatePageHeight) and (Y >= 0) and
            (UpdateModeManual.Top >= UpdateScopeNote.Top + UpdateScopeNote.Height);
end;

function LayoutUpdatePage: Boolean;
begin
  Result := ComputeUpdateLayout(False);
  if not Result then
    Result := ComputeUpdateLayout(True);
  if not Result then
    Log('AR: update_layout overflow=1');
end;

procedure RefreshUpdateModeUI;
var
  GroupOn: Boolean;
begin
  // ZH: 统一刷新原生单选/复选、提示与布局；升级默认沿用现有设置，启用更改后才允许选择。
  // EN: Refresh native radio/check controls, hint and layout from one state; upgrades keep existing settings by default and allow selection only after opting in.
  if (UpdateModeCode = UPDATE_MODE_UPDATE_ON_EXIT) and (UPDATE_EXIT_AUTO_AVAILABLE = 0) then
    UpdateModeCode := UPDATE_MODE_DOWNLOAD_ASK;
  GroupOn := (not UpdateExistingAtPage) or UpdateChangeChoice;
  UpdateChangeCheck.Visible := UpdateExistingAtPage;
  UpdateChangeCheck.Enabled := UpdateExistingAtPage;
  UpdateChangeCheck.TabStop := UpdateExistingAtPage;
  UpdateChangeCheck.Checked := UpdateChangeChoice;
  UpdateKeepNote.Visible := UpdateExistingAtPage and (not UpdateChangeChoice);
  UpdateKeepNote.Caption := CustomMessage('UpdateKeepNote');
  UpdateScopeNote.Caption := CustomMessage('UpdateScopeNote');
  UpdateModeManual.Caption := CustomMessage('UpdateModeManual');
  UpdateModeCheckStartup.Caption := CustomMessage('UpdateModeCheckStartup');
  UpdateModeDownloadAsk.Caption := CustomMessage('UpdateModeDownloadAsk');
  if UPDATE_EXIT_AUTO_AVAILABLE = 1 then
    UpdateModeUpdateOnExit.Caption := CustomMessage('UpdateModeUpdateOnExit')
  else
    UpdateModeUpdateOnExit.Caption := CustomMessage('UpdateModeUpdateOnExitUnavailable');
  UpdateManualNetCheck.Caption := CustomMessage('UpdateManualNetCheck');
  UpdateModeManual.Checked := UpdateModeCode = UPDATE_MODE_MANUAL;
  UpdateModeCheckStartup.Checked := UpdateModeCode = UPDATE_MODE_CHECK_STARTUP;
  UpdateModeDownloadAsk.Checked := UpdateModeCode = UPDATE_MODE_DOWNLOAD_ASK;
  UpdateModeUpdateOnExit.Checked := (UpdateModeCode = UPDATE_MODE_UPDATE_ON_EXIT) and (UPDATE_EXIT_AUTO_AVAILABLE = 1);
  UpdateModeManual.Enabled := GroupOn;
  UpdateModeCheckStartup.Enabled := GroupOn;
  UpdateModeDownloadAsk.Enabled := GroupOn;
  UpdateModeUpdateOnExit.Enabled := GroupOn and (UPDATE_EXIT_AUTO_AVAILABLE = 1);
  UpdateModeManual.TabStop := GroupOn;
  UpdateModeCheckStartup.TabStop := GroupOn;
  UpdateModeDownloadAsk.TabStop := GroupOn;
  UpdateModeUpdateOnExit.TabStop := GroupOn and (UPDATE_EXIT_AUTO_AVAILABLE = 1);
  UpdateManualNetCheck.Visible := GroupOn and (UpdateModeCode = UPDATE_MODE_MANUAL);
  UpdateManualNetCheck.Enabled := UpdateManualNetCheck.Visible;
  UpdateManualNetCheck.TabStop := UpdateManualNetCheck.Visible;
  UpdateManualNetCheck.Checked := UpdateManualNetWanted;
  UpdateModeHint.Visible := GroupOn;
  UpdateModeHint.Caption := UpdateModeHintText(UpdateModeCode, UpdateManualNetWanted);
  LayoutUpdatePage;
end;

procedure RefreshUpdatePage;
var
  Dest: String;
  NewExisting: Boolean;
  ResetSelection: Boolean;
begin
  // ZH: 每次进入更新页按当前目录重算升级身份；改目录或新装/升级身份变化时回到该身份默认值（新装手动离线；升级沿用）。
  // EN: Re-evaluate upgrade identity from the current folder on every entry; a folder or fresh/upgrade change resets to that identity's default (fresh manual offline; upgrade keep).
  Dest := CurrentWizardDir;
  NewExisting := DirectoryHasInstallation(Dest);
  ResetSelection := False;
  if not UpdatePageInitialized then
    ResetSelection := True
  else if (UpdateLastDestination <> '') and (not SameText(UpdateLastDestination, Dest)) then
    ResetSelection := True
  else if NewExisting <> UpdateExistingAtPage then
    ResetSelection := True;
  if ResetSelection then
  begin
    UpdateModeCode := UPDATE_MODE_MANUAL;
    UpdateManualNetWanted := False;
    UpdateChangeChoice := False;
  end;
  UpdateLastDestination := Dest;
  UpdateExistingAtPage := NewExisting;
  UpdatePageInitialized := True;
  RefreshUpdateModeUI;
  Log('AR: update_page dir_ready=' + IntToStr(FlagInt(IsAbsoluteDestination(Dest))) + ' upgrade=' + IntToStr(FlagInt(UpdateExistingAtPage)) + ' change=' + IntToStr(FlagInt(UpdateChangeChoice)) + ' mode=' + IntToStr(UpdateModeCode) + ' network=' + IntToStr(FlagInt((UpdateModeCode <> UPDATE_MODE_MANUAL) or UpdateManualNetWanted)));
  if UpdateExistingAtPage and (not UpdateChangeChoice) then
    WizardForm.ActiveControl := UpdateChangeCheck
  else if UpdateModeCode = UPDATE_MODE_CHECK_STARTUP then
    WizardForm.ActiveControl := UpdateModeCheckStartup
  else if UpdateModeCode = UPDATE_MODE_DOWNLOAD_ASK then
    WizardForm.ActiveControl := UpdateModeDownloadAsk
  else if (UpdateModeCode = UPDATE_MODE_UPDATE_ON_EXIT) and (UPDATE_EXIT_AUTO_AVAILABLE = 1) then
    WizardForm.ActiveControl := UpdateModeUpdateOnExit
  else
    WizardForm.ActiveControl := UpdateModeManual;
end;

procedure UpdateModeManualClick(Sender: TObject);
begin
  UpdateModeCode := UPDATE_MODE_MANUAL;
  RefreshUpdateModeUI;
end;

procedure UpdateModeCheckStartupClick(Sender: TObject);
begin
  UpdateModeCode := UPDATE_MODE_CHECK_STARTUP;
  RefreshUpdateModeUI;
end;

procedure UpdateModeDownloadAskClick(Sender: TObject);
begin
  UpdateModeCode := UPDATE_MODE_DOWNLOAD_ASK;
  RefreshUpdateModeUI;
end;

procedure UpdateModeUpdateOnExitClick(Sender: TObject);
begin
  if UPDATE_EXIT_AUTO_AVAILABLE = 1 then
    UpdateModeCode := UPDATE_MODE_UPDATE_ON_EXIT
  else
    UpdateModeCode := UPDATE_MODE_DOWNLOAD_ASK;
  RefreshUpdateModeUI;
end;

procedure UpdateManualNetClick(Sender: TObject);
begin
  UpdateManualNetWanted := UpdateManualNetCheck.Checked;
  RefreshUpdateModeUI;
end;

procedure UpdateChangeClick(Sender: TObject);
begin
  if not UpdateExistingAtPage then
  begin
    UpdateChangeChoice := False;
    RefreshUpdateModeUI;
    Exit;
  end;
  UpdateChangeChoice := UpdateChangeCheck.Checked;
  RefreshUpdateModeUI;
  Log('AR: update_change change=' + IntToStr(FlagInt(UpdateChangeChoice)));
end;

procedure FreezeUpdatePolicySelection;
begin
  // ZH: 在 ssInstall 复制前冻结最终选择；静默不写、升级未勾选不写、新装保持手动离线默认不写；失败/取消不会到达 ssPostInstall。
  // EN: Freeze the final choice before copying at ssInstall; silent never writes, unchanged upgrades never write, and fresh manual offline default never writes; failure/cancel never reaches ssPostInstall.
  FrozenUpdateMode := UpdateModeCode;
  FrozenUpdateAllowNetwork := (FrozenUpdateMode <> UPDATE_MODE_MANUAL) or UpdateManualNetWanted;
  FrozenUpdateWrite := False;
  FrozenUpdateExplicit := False;
  if FrozenUpdateMode = UPDATE_MODE_UPDATE_ON_EXIT then
  begin
    if UPDATE_EXIT_AUTO_AVAILABLE = 0 then
    begin
      FrozenUpdateMode := UPDATE_MODE_DOWNLOAD_ASK;
      FrozenUpdateAllowNetwork := True;
    end;
  end;
  if WizardSilent then Exit;
  if FrozenUpgrade then
  begin
    if UpdateChangeChoice then
    begin
      FrozenUpdateWrite := True;
      FrozenUpdateExplicit := True;
    end;
  end
  else
  begin
    if (FrozenUpdateMode <> UPDATE_MODE_MANUAL) or FrozenUpdateAllowNetwork then
    begin
      FrozenUpdateWrite := True;
      FrozenUpdateExplicit := True;
    end;
  end;
end;


function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  TargetDir, Nonce, RequestedUtc, Detail: String;
  Pids: TProcessIdList;
  SessionHandle, ErrorCode: DWORD;
  Attempt, Count, UserChoice, Outcome: Integer;
  Ok: Boolean;
begin
  // ZH: 在 Inno 检查文件占用/复制之前处理运行实例。先清理协议残留；新协议写 request 并等待 waiting/exiting/declined；仅 confirmed legacy 才在交互授权后用非强制 RmShutdown；UNCONFIRMED/静默旧版/超时/拒绝均安全中止、不覆盖。
  // EN: Handle running instances before Inno checks/uses files. Clean protocol leftovers first; the new protocol gets a request and waits for waiting/exiting/declined; only confirmed legacy gets non-forced RmShutdown after interactive consent; unconfirmed/silent-legacy/timeout/declined all abort safely without overwriting.
  NeedsRestart := False;
  Result := '';
  TargetDir := NormalizeDestination(ExpandConstant('{app}'));
  Log('AR: prepare_install dir_ready=' + IntToStr(FlagInt(IsAbsoluteDestination(TargetDir))));
  for Attempt := 1 to MAX_CLOSE_ATTEMPTS do
  begin
    // ZH: 占用检查异常绝不能当作空闲；查询函数内部已兜底，外层再保护一次，统一走可重试/取消的阻断提示。
    // EN: A running-instance check exception must never be treated as idle; QueryTargetProcesses guards internally and this outer guard routes any escape to the same blocking Retry/Cancel prompt.
    Ok := False;
    try
      Ok := QueryTargetProcesses(TargetDir, Pids, SessionHandle, ErrorCode);
    except
      EndRmSession(SessionHandle);
      ErrorCode := RM_QUERY_EXCEPTION_CODE;
      Ok := False;
      Log('AR: close_check exception');
    end;
    if not Ok then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseFiles(Pids);
      Log('AR: close_check failed');
      if WizardSilent then
      begin
        Result := CloseCheckMessage(ErrorCode);
        Exit;
      end;
      UserChoice := MsgBox(CloseCheckMessage(ErrorCode), mbError, MB_RETRYCANCEL);
      if UserChoice = idRetry then Continue;
      Result := CustomMessage('InstallCancelledByUser');
      Exit;
    end;
    Count := GetArrayLength(Pids);
    CleanupCloseFiles(Pids);
    if Count = 0 then
    begin
      EndRmSession(SessionHandle);
      Log('AR: prepare_install running=0');
      Exit;
    end;
    Log('AR: prepare_install running=' + IntToStr(Count));
    Nonce := MakeNonce(TargetDir);
    RequestedUtc := UtcNowIso();
    if not WizardSilent then
      ShowPrepareStatus(CustomMessage('WaitingForCloseStatus'));
    try
      TryCloseViaProtocol(TargetDir, Nonce, RequestedUtc, Pids, Outcome, Detail, ErrorCode);
    except
      Outcome := CLOSE_OUTCOME_QUERY_FAILED;
      ErrorCode := RM_QUERY_EXCEPTION_CODE;
      Log('AR: close_check exception');
    end;
    Log('AR: prepare_install attempt=' + IntToStr(Attempt));
    if Outcome = CLOSE_OUTCOME_EXITED then
    begin
      EndRmSession(SessionHandle);
      Log('AR: prepare_install result=protocol_exited');
      Exit;
    end;
    if Outcome = CLOSE_OUTCOME_DECLINED then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseRound(Pids, Nonce);
      Log('AR: prepare_install result=declined');
      Result := FmtMessage(CustomMessage('CloseDeclined'), [Detail]);
      Exit;
    end;
    if Outcome = CLOSE_OUTCOME_REQUEST_FAILED then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseRound(Pids, Nonce);
      Log('AR: prepare_install result=request_failed');
      Result := CustomMessage('CloseRequestWriteFailed');
      Exit;
    end;
    if Outcome = CLOSE_OUTCOME_QUERY_FAILED then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseRound(Pids, Nonce);
      Log('AR: prepare_install result=query_failed');
      if WizardSilent then
      begin
        Result := CloseCheckMessage(ErrorCode);
        Exit;
      end;
      UserChoice := MsgBox(CloseCheckMessage(ErrorCode), mbError, MB_RETRYCANCEL);
      if UserChoice = idRetry then Continue;
      Result := CloseCheckMessage(ErrorCode);
      Exit;
    end;
    if Outcome = CLOSE_OUTCOME_TIMEOUT then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseRound(Pids, Nonce);
      Log('AR: prepare_install result=timeout');
      if WizardSilent then
      begin
        Result := CustomMessage('CloseFailedTimeout');
        Exit;
      end;
      UserChoice := MsgBox(CustomMessage('CloseTimeoutPrompt'), mbError, MB_RETRYCANCEL);
      if UserChoice = idRetry then Continue;
      Result := CustomMessage('CloseFailedTimeout');
      Exit;
    end;
    if Outcome = CLOSE_OUTCOME_UNCONFIRMED then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseRound(Pids, Nonce);
      Log('AR: prepare_install result=unconfirmed');
      if WizardSilent then
      begin
        Result := CustomMessage('UnconfirmedAbort');
        Exit;
      end;
      UserChoice := MsgBox(CustomMessage('UnconfirmedPrompt'), mbError, MB_RETRYCANCEL);
      if UserChoice = idRetry then Continue;
      Result := CustomMessage('UnconfirmedAbort');
      Exit;
    end;
    // ZH: 仅 confirmed legacy：交互提醒保存并允许取消，授权后仅非强制 RmShutdown(...0,0)；静默直接失败、不关闭旧版。
    // EN: Confirmed legacy only: interactive warns to save and allows cancel, then non-forced RmShutdown(...0,0) after consent; silent fails without closing legacy.
    Log('AR: prepare_install legacy_confirmed=1');
    if WizardSilent then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseRound(Pids, Nonce);
      Log('AR: prepare_install result=silent_legacy_blocked');
      Result := CustomMessage('SilentInstanceRunning');
      Exit;
    end;
    UserChoice := MsgBox(FmtMessage(CustomMessage('LegacyClosePrompt'), [TargetDir]), mbConfirmation, MB_OKCANCEL or MB_DEFBUTTON2);
    Log('AR: close_consent ok=' + IntToStr(FlagInt(UserChoice = idOk)));
    if UserChoice <> idOk then
    begin
      EndRmSession(SessionHandle);
      CleanupCloseRound(Pids, Nonce);
      Result := CustomMessage('InstallCancelledByUser');
      Exit;
    end;
    Log('AR: legacy_close requested');
    if SessionHandle <> 0 then
    begin
      if RmShutdown(SessionHandle, 0, 0) <> RM_ERROR_SUCCESS then
        Log('AR: legacy_close api_failed');
      EndRmSession(SessionHandle);
    end;
    if WaitTargetClear(TargetDir, CLOSE_LEGACY_TICKS, CLOSE_RM_RECHECK_EVERY, ErrorCode) then
    begin
      CleanupCloseRound(Pids, Nonce);
      Log('AR: legacy_close result=exited');
      Log('AR: prepare_install result=legacy_exited');
      Exit;
    end;
    Log('AR: legacy_close result=timeout');
    CleanupCloseRound(Pids, Nonce);
    UserChoice := MsgBox(CustomMessage('LegacyRetryPrompt'), mbError, MB_RETRYCANCEL);
    if UserChoice = idRetry then Continue;
    Result := CustomMessage('CloseFailedTimeout');
    Exit;
  end;
  Log('AR: prepare_install attempts_exhausted');
  Result := CustomMessage('CloseFailedTimeout');
end;
procedure DesktopCheckClick(Sender: TObject);
begin
  // ZH: 原生独立复选框 ↔ 隐藏任务状态双向同步；[Icons]/摘要/完成页都读取同一任务状态。
  // EN: Native independent checkbox stays in two-way sync with hidden task state; [Icons]/summary/finished page all read the same task state.
  if DesktopCheck.Checked then
    WizardSelectTasks('desktopicon')
  else
    WizardSelectTasks('!desktopicon');
  Log('AR: task_desktop checked=' + IntToStr(FlagInt(DesktopCheck.Checked)));
end;

procedure LanguageCheckClick(Sender: TObject);
begin
  // ZH: 仅升级目录可改语言；非升级目录强行取消并清掉任务，避免残留覆盖。
  // EN: Only an upgrade destination can change the language; a non-upgrade destination unchecks and clears the task so no stale override remains.
  if not CurrentUpgrade then
  begin
    LanguageCheck.Checked := False;
    WizardSelectTasks('!changelanguage');
    Exit;
  end;
  if LanguageCheck.Checked then
    WizardSelectTasks('changelanguage')
  else
    WizardSelectTasks('!changelanguage');
  Log('AR: task_language checked=' + IntToStr(FlagInt(LanguageCheck.Checked)));
end;

function ComputeTasksLayout(const NoteCaption: String; Compact: Boolean): Boolean;
var
  NoteHeight, GapNoteGroup, GroupHeight, GapGroupCheck, GapChecks, CheckHeight, Bottom, MarginBottom: Integer;
begin
  // ZH: 复用原生顶部说明并按 DPI 计算安全边距/文字高度；复选框是原生 TNewCheckBox，不再让列表自绘字形贴左裁切。
  // EN: Reuse the native top note and compute safe margins/text height by DPI; checkboxes are native TNewCheckBox controls, so no list-drawn glyph is clipped at the left edge.
  OptionsNote.Caption := NoteCaption;
  WizardForm.AdjustLabelHeight(OptionsNote);
  NoteHeight := OptionsNote.Height;
  if NoteHeight < ScaleY(14) then
    NoteHeight := ScaleY(14);
  if Compact then
  begin
    GapNoteGroup := ScaleY(4);
    GroupHeight := 0;
    GapGroupCheck := 0;
    GapChecks := ScaleY(6);
  end
  else
  begin
    GapNoteGroup := ScaleY(10);
    GroupHeight := OptionsGroupLabel.Height;
    GapGroupCheck := ScaleY(4);
    GapChecks := ScaleY(10);
  end;
  CheckHeight := ScaleY(17);
  OptionsGroupTop := OptionsNote.Top + NoteHeight + GapNoteGroup;
  if Compact then
    OptionsDesktopTop := OptionsGroupTop
  else
    OptionsDesktopTop := OptionsGroupTop + GroupHeight + GapGroupCheck;
  OptionsLanguageTop := OptionsDesktopTop + CheckHeight + GapChecks;
  if CurrentUpgrade then
    Bottom := OptionsLanguageTop + CheckHeight
  else
    Bottom := OptionsDesktopTop + CheckHeight;
  MarginBottom := ScaleY(8);
  Result := (OptionsDesktopTop >= OptionsNote.Top + NoteHeight) and (Bottom + MarginBottom <= OptionsPageHeight);
  OptionsGroupLabel.Visible := not Compact;
  OptionsGroupLabel.Left := OptionsSafeLeft;
  OptionsGroupLabel.Top := OptionsGroupTop;
  DesktopCheck.Left := OptionsSafeLeft;
  DesktopCheck.Top := OptionsDesktopTop;
  DesktopCheck.Width := OptionsCheckWidth;
  DesktopCheck.Height := CheckHeight;
  LanguageCheck.Left := OptionsSafeLeft;
  LanguageCheck.Top := OptionsLanguageTop;
  LanguageCheck.Width := OptionsCheckWidth;
  LanguageCheck.Height := CheckHeight;
end;

procedure UpdateTasksLayout;
var
  FullNote, ShortNote: String;
begin
  if CurrentUpgrade then
    FullNote := CustomMessage('OptionsUpgradeNote')
  else
    FullNote := CustomMessage('LanguageAppNote') + ' ' + CustomMessage('OptionsDesktopNote');
  ShortNote := CustomMessage('OptionsShortNote');
  if ComputeTasksLayout(FullNote, False) then Exit;
  if ComputeTasksLayout(ShortNote, False) then Exit;
  if ComputeTasksLayout(ShortNote, True) then Exit;
  Log('AR: tasks_layout overflow=1');
end;

procedure RefreshTasksPage;
var
  Dest: String;
begin
  // ZH: 每次进入任务页都按当前目录重算升级身份；返回改目录后，不适用或跨目录残留的改语言勾选被清掉。
  // EN: Re-evaluate upgrade identity from the current folder on every entry to the tasks page; a returned destination clears inapplicable or cross-folder stale change-language checks.
  Dest := CurrentWizardDir;
  CurrentUpgrade := DirectoryHasInstallation(Dest);
  if (LastTasksDestination <> '') and (not SameText(LastTasksDestination, Dest)) then
    WizardSelectTasks('!changelanguage');
  LastTasksDestination := Dest;
  if not CurrentUpgrade then
    WizardSelectTasks('!changelanguage');
  DesktopCheck.Checked := WizardIsTaskSelected('desktopicon');
  LanguageCheck.Visible := CurrentUpgrade;
  LanguageCheck.Enabled := CurrentUpgrade;
  LanguageCheck.TabStop := CurrentUpgrade;
  if CurrentUpgrade then
    LanguageCheck.Checked := WizardIsTaskSelected('changelanguage')
  else
    LanguageCheck.Checked := False;
  UpdateTasksLayout;
  Log('AR: tasks_page dir_ready=' + IntToStr(FlagInt(IsAbsoluteDestination(Dest))) + ' upgrade=' + IntToStr(FlagInt(CurrentUpgrade)) + ' desktop=' + IntToStr(FlagInt(DesktopCheck.Checked)) + ' language=' + IntToStr(FlagInt(LanguageCheck.Checked)));
  if DesktopCheck.Visible and DesktopCheck.Enabled then
    WizardForm.ActiveControl := DesktopCheck;
end;

procedure RestoreTasksLayoutFromBaseline;
begin
  // ZH: 仅用于极端字体/超长文案的兜底：短提示 + 紧凑布局；不创建重复控件、不移动文字伪造边距。
  // EN: Last-resort fallback for extreme fonts/long copy: short note + compact layout; no duplicate controls and no space-shifted text faking margins.
  ComputeTasksLayout(CustomMessage('OptionsShortNote'), True);
end;

procedure UpdateFinishedText;
var
  BodyText: String;
  TargetTop: Integer;
  OldCaption: String;
  OldRunTop: Integer;
begin
  // ZH: 原生重启提示使用同一完成正文控件并显示 Yes/No 单选项；检测到即保持原样。错误/取消走准备页或原生流程，不进入正常完成覆盖。
  // EN: The native restart prompt reuses this same finished text control and shows Yes/No radios; when present leave everything untouched. Errors/cancel use the preparing page or native flow and never enter this normal-completion override.
  if WizardForm.YesRadio.Visible or WizardForm.NoRadio.Visible then
    Exit;
  if FrozenUpgrade then
    BodyText := CustomMessage('FinishedUpgradeBody')
  else if WizardIsTaskSelected('desktopicon') then
    BodyText := CustomMessage('FinishedFreshBody')
  else
    BodyText := CustomMessage('FinishedFreshBodyStart');
  OldCaption := WizardForm.FinishedLabel.Caption;
  OldRunTop := WizardForm.RunList.Top;
  WizardForm.FinishedLabel.Caption := BodyText + #13#10;
  WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);
  TargetTop := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height;
  // ZH: 原生 ChangeFinishedLabel 的做法：按正文高度移动启动复选框所在的 RunList，并保持底部锚定，避免长文案覆盖复选框。
  // EN: Mirror native ChangeFinishedLabel: shift the RunList holding the launch checkbox by the body height while keeping bottom anchoring, so long copy cannot cover the checkbox.
  WizardForm.IncTopDecHeight(WizardForm.RunList, TargetTop - OldRunTop);
  if WizardForm.RunList.Height < ScaleY(40) then
  begin
    // ZH: 极端字体下回退到原生完成正文，保留启动复选框的可用空间。
    // EN: Under extreme fonts fall back to the native finished body so the launch checkbox keeps usable space.
    WizardForm.FinishedLabel.Caption := OldCaption;
    WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);
    WizardForm.IncTopDecHeight(WizardForm.RunList, OldRunTop - WizardForm.RunList.Top);
  end;
end;

procedure InitializeWizard;
begin
  // ZH: 选项页复用原生顶部说明，隐藏原生任务列表并创建两个原生独立 TNewCheckBox；只保留一套可见可操作选项。
  // EN: The options page reuses the native top note, hides the native task list and creates two native independent TNewCheckBox controls; only one visible operable set exists.
  // ZH: 独立“软件更新”页：原生四个 TNewRadioButton 加手动联网/更改更新方式原生复选框；这里只创建控件，不探测目录。
  // EN: Independent Software Updates page: four native TNewRadioButton controls plus native manual-network / change-update checkboxes; only controls are created here, with no folder probe.
  UpdatePage := CreateCustomPage(wpSelectTasks, CustomMessage('UpdatePolicyPageCaption'), CustomMessage('UpdatePolicyPageDesc'));
  UpdateExistingAtPage := False;
  UpdatePageInitialized := False;
  UpdateLastDestination := '';
  UpdateModeCode := UPDATE_MODE_MANUAL;
  UpdateManualNetWanted := False;
  UpdateChangeChoice := False;
  UpdateScopeNote := TNewStaticText.Create(UpdatePage);
  UpdateScopeNote.Parent := UpdatePage.Surface;
  UpdateScopeNote.AutoSize := False;
  UpdateScopeNote.WordWrap := True;
  UpdateScopeNote.Visible := True;
  UpdateChangeCheck := TNewCheckBox.Create(UpdatePage);
  UpdateChangeCheck.Parent := UpdatePage.Surface;
  UpdateChangeCheck.Caption := CustomMessage('UpdateChangeCheck');
  UpdateChangeCheck.Checked := False;
  UpdateChangeCheck.Visible := False;
  UpdateChangeCheck.Enabled := False;
  UpdateChangeCheck.TabStop := False;
  UpdateChangeCheck.TabOrder := 0;
  UpdateChangeCheck.OnClick := @UpdateChangeClick;
  UpdateKeepNote := TNewStaticText.Create(UpdatePage);
  UpdateKeepNote.Parent := UpdatePage.Surface;
  UpdateKeepNote.AutoSize := False;
  UpdateKeepNote.WordWrap := True;
  UpdateKeepNote.Visible := False;
  UpdateModeManual := TNewRadioButton.Create(UpdatePage);
  UpdateModeManual.Parent := UpdatePage.Surface;
  UpdateModeManual.Caption := CustomMessage('UpdateModeManual');
  UpdateModeManual.Checked := True;
  UpdateModeManual.Enabled := True;
  UpdateModeManual.TabStop := True;
  UpdateModeManual.TabOrder := 1;
  UpdateModeManual.OnClick := @UpdateModeManualClick;
  UpdateModeCheckStartup := TNewRadioButton.Create(UpdatePage);
  UpdateModeCheckStartup.Parent := UpdatePage.Surface;
  UpdateModeCheckStartup.Caption := CustomMessage('UpdateModeCheckStartup');
  UpdateModeCheckStartup.Checked := False;
  UpdateModeCheckStartup.Enabled := True;
  UpdateModeCheckStartup.TabStop := True;
  UpdateModeCheckStartup.TabOrder := 2;
  UpdateModeCheckStartup.OnClick := @UpdateModeCheckStartupClick;
  UpdateModeDownloadAsk := TNewRadioButton.Create(UpdatePage);
  UpdateModeDownloadAsk.Parent := UpdatePage.Surface;
  UpdateModeDownloadAsk.Caption := CustomMessage('UpdateModeDownloadAsk');
  UpdateModeDownloadAsk.Checked := False;
  UpdateModeDownloadAsk.Enabled := True;
  UpdateModeDownloadAsk.TabStop := True;
  UpdateModeDownloadAsk.TabOrder := 3;
  UpdateModeDownloadAsk.OnClick := @UpdateModeDownloadAskClick;
  UpdateModeUpdateOnExit := TNewRadioButton.Create(UpdatePage);
  UpdateModeUpdateOnExit.Parent := UpdatePage.Surface;
  if UPDATE_EXIT_AUTO_AVAILABLE = 1 then
    UpdateModeUpdateOnExit.Caption := CustomMessage('UpdateModeUpdateOnExit')
  else
    UpdateModeUpdateOnExit.Caption := CustomMessage('UpdateModeUpdateOnExitUnavailable');
  UpdateModeUpdateOnExit.Checked := False;
  UpdateModeUpdateOnExit.Enabled := (UPDATE_EXIT_AUTO_AVAILABLE = 1);
  UpdateModeUpdateOnExit.TabStop := (UPDATE_EXIT_AUTO_AVAILABLE = 1);
  UpdateModeUpdateOnExit.TabOrder := 4;
  UpdateModeUpdateOnExit.OnClick := @UpdateModeUpdateOnExitClick;
  UpdateManualNetCheck := TNewCheckBox.Create(UpdatePage);
  UpdateManualNetCheck.Parent := UpdatePage.Surface;
  UpdateManualNetCheck.Caption := CustomMessage('UpdateManualNetCheck');
  UpdateManualNetCheck.Checked := False;
  UpdateManualNetCheck.Enabled := False;
  UpdateManualNetCheck.Visible := False;
  UpdateManualNetCheck.TabStop := False;
  UpdateManualNetCheck.TabOrder := 5;
  UpdateManualNetCheck.OnClick := @UpdateManualNetClick;
  UpdateModeHint := TNewStaticText.Create(UpdatePage);
  UpdateModeHint.Parent := UpdatePage.Surface;
  UpdateModeHint.AutoSize := False;
  UpdateModeHint.WordWrap := True;
  UpdateModeHint.Visible := False;
  RefreshUpdateModeUI;

  OptionsNote := WizardForm.SelectTasksLabel;
  OptionsPageWidth := WizardForm.SelectTasksPage.ClientWidth;
  OptionsPageHeight := WizardForm.SelectTasksPage.ClientHeight;
  OptionsSafeLeft := ScaleX(4);
  OptionsCheckWidth := OptionsPageWidth - (OptionsSafeLeft * 2);
  if OptionsCheckWidth < ScaleX(120) then
    OptionsCheckWidth := OptionsPageWidth;
  WizardForm.TasksList.Visible := False;
  WizardForm.TasksList.TabStop := False;
  OptionsGroupLabel := TNewStaticText.Create(WizardForm.SelectTasksPage);
  OptionsGroupLabel.Parent := WizardForm.SelectTasksPage;
  OptionsGroupLabel.Caption := CustomMessage('OptionsGroupShortcuts');
  OptionsGroupLabel.AutoSize := True;
  OptionsGroupLabel.Left := OptionsSafeLeft;
  OptionsGroupLabel.Top := 0;
  DesktopCheck := TNewCheckBox.Create(WizardForm.SelectTasksPage);
  DesktopCheck.Parent := WizardForm.SelectTasksPage;
  DesktopCheck.Caption := CustomMessage('DesktopTask');
  DesktopCheck.Checked := False;
  DesktopCheck.Enabled := True;
  DesktopCheck.TabStop := True;
  DesktopCheck.TabOrder := 0;
  DesktopCheck.Left := OptionsSafeLeft;
  DesktopCheck.Top := 0;
  DesktopCheck.Width := OptionsCheckWidth;
  DesktopCheck.Height := ScaleY(17);
  DesktopCheck.OnClick := @DesktopCheckClick;
  LanguageCheck := TNewCheckBox.Create(WizardForm.SelectTasksPage);
  LanguageCheck.Parent := WizardForm.SelectTasksPage;
  LanguageCheck.Caption := CustomMessage('ChangeLanguageTask');
  LanguageCheck.Checked := False;
  LanguageCheck.Visible := False;
  LanguageCheck.Enabled := False;
  LanguageCheck.TabStop := False;
  LanguageCheck.TabOrder := 1;
  LanguageCheck.Left := OptionsSafeLeft;
  LanguageCheck.Top := 0;
  LanguageCheck.Width := OptionsCheckWidth;
  LanguageCheck.Height := ScaleY(17);
  LanguageCheck.OnClick := @LanguageCheckClick;
  UpdateTasksLayout;
  WizardInitialized := True;
  Log('AR: initialize_wizard dir_ready=0');
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  // ZH: 目录是否就绪只表示向导已初始化且当前目录是绝对路径；不记录任何个人路径。
  // EN: dir_ready only means the wizard is initialized and the current folder is absolute; no personal path is logged.
  Log('AR: page_changed page=' + IntToStr(CurPageID) + ' dir_ready=' + IntToStr(FlagInt(IsAbsoluteDestination(CurrentWizardDir))));
  if CurPageID = wpSelectTasks then
    RefreshTasksPage;
  if CurPageID = UpdatePage.ID then
    RefreshUpdatePage;
  if CurPageID = wpFinished then
    UpdateFinishedText;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  Lines, Dest: String;
  UpgradeMode, DesktopSelected, LanguageSelected: Boolean;
  UpdateSummary: String;
begin
  // ZH: 只显示能确定的信息：目标版本、当前最终目录、快捷方式和语言处理；模式按当前最终目录实时判断，不显示未知旧版本/旧语言。
  // EN: Show only what is known: target version, current final folder, shortcut and language handling; mode is evaluated live from the current final folder and no unknown old version/language is shown.
  Dest := CurrentWizardDir;
  UpgradeMode := DirectoryHasInstallation(Dest);
  DesktopSelected := WizardIsTaskSelected('desktopicon');
  LanguageSelected := UpgradeMode and WizardIsTaskSelected('changelanguage');
  Lines := 'ArrayReader {#ARRAYREADER_VERSION}' + NewLine + NewLine;
  if UpgradeMode then
    Lines := Lines + CustomMessage('SummaryModeLabel') + CustomMessage('SummaryModeUpgrade') + NewLine
  else
    Lines := Lines + CustomMessage('SummaryModeLabel') + CustomMessage('SummaryModeFresh') + NewLine;
  Lines := Lines + FmtMessage(CustomMessage('SummaryTargetLine'), [Dest]) + NewLine;
  if DesktopSelected then
    Lines := Lines + CustomMessage('SummaryShortcutLabel') + CustomMessage('SummaryShortcutDesktop') + NewLine
  else
    Lines := Lines + CustomMessage('SummaryShortcutLabel') + CustomMessage('SummaryShortcutStart') + NewLine;
  if UpgradeMode then
  begin
    if LanguageSelected then
      Lines := Lines + CustomMessage('SummaryLanguageLabel') + CustomMessage('SummaryLangUpgradeChange') + NewLine
    else
      Lines := Lines + CustomMessage('SummaryLanguageLabel') + CustomMessage('SummaryLangUpgradeKeep') + NewLine;
  end
  else
    Lines := Lines + CustomMessage('SummaryLanguageLabel') + CustomMessage('SummaryLangFresh') + NewLine;
  // ZH: 摘要显示最终更新选择或沿用现有设置；与页面读取同一状态。
  // EN: The summary shows the final update choice or Keep; it reads the same state as the page.
  UpdateSummary := UpdateSummaryText(UpgradeMode);
  Lines := Lines + CustomMessage('SummaryUpdateLabel') + UpdateSummary + NewLine;
  Log('AR: ready_memo dir_ready=' + IntToStr(FlagInt(IsAbsoluteDestination(Dest))) + ' upgrade=' + IntToStr(FlagInt(UpgradeMode)) + ' desktop=' + IntToStr(FlagInt(DesktopSelected)) + ' language=' + IntToStr(FlagInt(LanguageSelected)) + ' update=' + IntToStr(UpdateModeCode) + ' update_change=' + IntToStr(FlagInt(UpdateChangeChoice)) + ' update_network=' + IntToStr(FlagInt((UpdateModeCode <> UPDATE_MODE_MANUAL) or UpdateManualNetWanted)));
  Result := Lines;
end;

function LanguageCode: String;
begin
  if ActiveLanguage = 'chinesesimplified' then
    Result := 'zh-CN'
  else
    Result := 'en-US';
end;

procedure FreezeUpgradeState;
var
  FinalDir: String;
begin
  // ZH: 只在 ssInstall 复制前按最终 {app} 冻结新装/升级身份；之后不再探测 EXE。
  // EN: Freeze fresh/upgrade identity only at ssInstall from the final {app} before copy; the EXE is never probed again afterwards.
  FinalDir := NormalizeDestination(ExpandConstant('{app}'));
  FrozenUpgrade := DirectoryHasInstallation(FinalDir);
  UpgradeStateFrozen := True;
  FreezeUpdatePolicySelection();
  Log('AR: freeze dir_ready=' + IntToStr(FlagInt(IsAbsoluteDestination(FinalDir))) + ' upgrade=' + IntToStr(FlagInt(FrozenUpgrade)));
end;

function TryWriteLanguageFile(const DataDir, Name, Code, FailMessage: String): Boolean;
begin
  Result := SaveStringToFile(DataDir + '\' + Name, Code + #13#10, False);
  if not Result then
  begin
    Log('AR: language_write failed=' + Name);
    MsgBox(FmtMessage(FailMessage, [Name]), mbError, MB_OK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  DataDir: String;
  Code: String;
  WroteLanguage: Boolean;
begin
  // ZH: ssInstall 在文件复制前调用（Ready 页之后，{app} 已按用户最终选择）；冻结后复制，ssPostInstall 只用冻结值。
  // EN: ssInstall runs before files are copied (after the Ready page, with the final chosen {app}); freeze before copy and let ssPostInstall use only the frozen value.
  if CurStep = ssInstall then
  begin
    Log('AR: ss_install dir_ready=1');
    FreezeUpgradeState();
    Exit;
  end;
  if CurStep <> ssPostInstall then Exit;
  if not UpgradeStateFrozen then
    RaiseException('ArrayReader installer: upgrade state was not frozen before copying files');
  Log('AR: ss_post_install frozen_upgrade=' + IntToStr(FlagInt(FrozenUpgrade)));
  DataDir := ExpandConstant('{localappdata}' + AR_DATA_DIR_SUFFIX);
  ForceDirectories(DataDir);
  Code := LanguageCode();
  WroteLanguage := False;
  // ZH: 全新安装：写一次性安装语言意向（即使“暂不启动”，以后从快捷方式首开仍生效）。
  // EN: Fresh install: write one-shot install language intent (effective later from a shortcut even after do not launch now).
  if (not FrozenUpgrade) then
  begin
    TryWriteLanguageFile(DataDir, 'install_language.txt', Code, CustomMessage('LanguageWriteFailed'));
    WroteLanguage := True;
  end;
  // ZH: 升级/修复默认不写语言文件；只有用户明确勾选任务，才写一次性 override，并用专属失败提示。
  // EN: Upgrade/repair writes no language file by default; only the explicit checked task writes a one-shot override with its own failure message.
  if FrozenUpgrade and WizardIsTaskSelected('changelanguage') then
  begin
    TryWriteLanguageFile(DataDir, 'language_override.txt', Code, CustomMessage('LanguageWriteFailedUpgrade'));
    WroteLanguage := True;
  end;
  // ZH: 仅在成功复制后的 ssPostInstall 且冻结选择为“需写”时写一次性交接；静默、保留原设置、默认手动离线、取消和失败都不写。
  // EN: Write the one-shot handoff only in ssPostInstall after a successful copy and only when the frozen choice requires it; silent, keep-existing, default manual offline, cancel and failure never write.
  if FrozenUpdateWrite then
  begin
    if WriteUpdatePreferenceHandoff(DataDir, FrozenUpdateMode, FrozenUpdateAllowNetwork) then
      Log('AR: update_preference_handoff written=1 mode=' + IntToStr(FrozenUpdateMode) + ' network=' + IntToStr(FlagInt(FrozenUpdateAllowNetwork)) + ' explicit=' + IntToStr(FlagInt(FrozenUpdateExplicit)))
    else
    begin
      Log('AR: update_preference_handoff written=0 failed=1');
      MsgBox(FmtMessage(CustomMessage('UpdateHandoffWriteFailed'), [UPDATE_HANDOFF_NAME]), mbError, MB_OK);
    end;
  end
  else
    Log('AR: update_preference_handoff written=0');

  if not WroteLanguage then
    Log('AR: language_handoff none=1');
end;
