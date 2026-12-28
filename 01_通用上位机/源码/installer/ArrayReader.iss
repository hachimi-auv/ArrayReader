; ZH: ArrayReader Windows 安装向导源码（Inno Setup 6.7.3 本地工具链；最低语法基线 6.5.2：PNG向导图与 x64compatible）。
; EN: ArrayReader Windows installer wizard source (local Inno Setup 6.7.3; minimum syntax baseline 6.5.2 for PNG wizard images and x64compatible).
; ZH: 当前源码阶段只做静态检查与离线设计预览，不运行 ISCC、不生成安装包。
; EN: This source stage performs static checks and an offline design preview only; ISCC is not run and no installer is built.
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
; ZH: 显式启用欢迎页。全新安装必须看到品牌首屏；升级/修复仍由 ShouldSkipPage(wpWelcome) 按已有安装跳过。
; EN: Explicitly enable the welcome page: fresh installs must show the brand welcome while upgrade/repair still skips it via ShouldSkipPage(wpWelcome) based on the existing install.
DisableWelcomePage=no
; ZH: 显式保留安装位置页。升级也能返回此页并沿用已有目录预填；不使用自动跳过。
; EN: Explicitly keep the install-location page. Upgrades can return to it with the existing folder prefilled; automatic hiding is disabled.
DisableDirPage=no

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
chinesesimplified.WelcomeLabel2=连接阵列读出板，查看实时热图并回放采集记录。%n%n仅为当前用户安装。软件首次启动将使用本次选择的语言，之后可在命令面板切换。
chinesesimplified.WizardSelectDir=选择安装位置
chinesesimplified.SelectDirDesc=ArrayReader 将安装到哪里？
chinesesimplified.SelectDirLabel3=ArrayReader 将仅为当前用户安装到以下文件夹。安装向导与软件首次启动将使用本次选择的语言。
chinesesimplified.SelectDirBrowseLabel=继续请点“下一步”，或点“浏览”选择其他文件夹；路径无效或不可写时请返回修改或选择其他位置。%n%n升级已有安装时，只有勾选“同时更改软件语言”才会更改软件语言，否则保留原有语言。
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
chinesesimplified.FinishedLabel=ArrayReader 已安装完成。可从开始菜单启动。
english.WelcomeLabel1=Install ArrayReader
english.WelcomeLabel2=Connect a readout board, view live heatmaps and replay recordings.%n%nInstall for the current user only. The app will start in the selected language; you can change it later in the Command Palette.
english.WizardSelectDir=Choose Install Location
english.SelectDirDesc=Where should ArrayReader be installed?
english.SelectDirLabel3=ArrayReader will be installed for the current user only into the following folder. The setup language is also the app language on first start.
english.SelectDirBrowseLabel=Click Next to continue, or Browse to choose another folder. If the path is invalid or not writable, go back and choose another location.%n%nWhen updating an existing install, the app language changes only if Also change the app language is checked.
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
english.FinishedLabel=ArrayReader has been installed. You can start it from the Start menu.

[CustomMessages]
; ZH: 以下 CustomMessages 均由下方 [Code] 或 [Tasks]/[Run] 真实调用，不存在只定义不展示的文案。
; EN: Every CustomMessage below is actually used by [Code], [Tasks] or [Run]; none is left defined but unused.
; ZH: LanguageAppNote 用于安装选项页的新鲜安装说明（首次启动语言与以后在命令面板切换）。
; EN: LanguageAppNote is used on the Install Options page for a fresh install (first-start language and the Command Palette later).
chinesesimplified.LanguageAppNote=软件首次启动将使用本次选择的语言。之后可在命令面板切换。
english.LanguageAppNote=The app will start in the selected language. You can change it later in the Command Palette.
chinesesimplified.ChangeLanguageTask=同时将软件语言更改为「简体中文」
english.ChangeLanguageTask=Also change the app language to English
chinesesimplified.LaunchApplication=启动 ArrayReader
english.LaunchApplication=Launch ArrayReader
chinesesimplified.LanguageWriteFailed=无法写入安装语言文件 %1；首次启动将按系统语言回退。
english.LanguageWriteFailed=Could not write the installation language file %1; the first start will fall back to the system language.
; ZH: 升级写入 language_override.txt 失败时不能套用新装回退措辞：已有用户继续使用原有软件语言。
; EN: A failed upgrade language_override.txt write must not reuse the fresh-install fallback wording: existing users keep their current app language.
chinesesimplified.LanguageWriteFailedUpgrade=无法写入语言切换文件 %1；ArrayReader 将继续使用原有软件语言。
english.LanguageWriteFailedUpgrade=Could not write the language override file %1; ArrayReader will keep its current app language.
chinesesimplified.OptionsDesktopNote=桌面快捷方式默认不勾选。
english.OptionsDesktopNote=The desktop shortcut is off by default.
chinesesimplified.OptionsUpgradeNote=此目录已有 ArrayReader：将更新或修复，并保留主题、工作区、记录和联网设置。不勾选“同时更改软件语言”将保留原有软件语言。桌面快捷方式默认不勾选。
english.OptionsUpgradeNote=ArrayReader already exists in this folder: it will be updated or repaired while keeping themes, workspace, recordings and network settings. Leave the app-language change unchecked to keep the current app language. The desktop shortcut is off by default.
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
chinesesimplified.FinishedFreshBody=ArrayReader 已安装完成。以后可从开始菜单或桌面快捷方式启动。
english.FinishedFreshBody=ArrayReader has been installed. You can start it later from the Start menu or the desktop shortcut.
; ZH: 未勾选桌面快捷方式时只承诺开始菜单，避免暗示已经创建桌面快捷方式。
; EN: With the desktop shortcut unchecked, promise only the Start menu so no existing desktop shortcut is implied.
chinesesimplified.FinishedFreshBodyStart=ArrayReader 已安装完成。以后可从开始菜单启动。
english.FinishedFreshBodyStart=ArrayReader has been installed. You can start it later from the Start menu.
chinesesimplified.FinishedUpgradeBody=ArrayReader 更新或修复完成。已有的主题、工作区、记录和联网设置已保留。
english.FinishedUpgradeBody=ArrayReader has been updated or repaired. Existing themes, workspace, recordings and network settings were kept.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
; ZH: 升级/修复时默认不勾选 → 不改动已选应用语言；勾选才写 language_override.txt。路径改变后不会残留此勾选。
; EN: Unchecked by default on upgrade/repair -> keep the chosen application language; checking writes language_override.txt. The check never survives a destination change.
Name: "changelanguage"; Description: "{cm:ChangeLanguageTask}"; Flags: unchecked; Check: IsUpgrade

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
Filename: "{app}\ArrayReader.exe"; Description: "{cm:LaunchApplication}"; Flags: nowait postinstall skipifsilent

[Code]
// ZH: 升级/修复判断必须在复制文件前、按最终选定 {app} 冻结；不能到 ssPostInstall 再看 EXE（那时新 EXE 已经存在）。
// EN: Upgrade state must be frozen from the final chosen {app} BEFORE files are copied. Never re-check the EXE in
// EN: ssPostInstall: by then the fresh EXE exists and even a first install would be misclassified as an upgrade.
var
  FrozenUpgrade: Boolean;
  UpgradeStateFrozen: Boolean;
  OptionsNote: TNewStaticText;
  NativeTasksLabel: String;
  TasksListBaseTop: Integer;
  TasksListBaseHeight: Integer;
  NoteBaseHeight: Integer;

function IsUpgrade: Boolean;
begin
  // ZH: 页面任务/摘要/跳过欢迎页时使用当前最终目录；安装阶段只使用 ssInstall 冻结值 FrozenUpgrade。
  // EN: Pages (tasks/summary/welcome-skip) inspect the current final folder; installation steps use only the value frozen at ssInstall.
  Result := FileExists(ExpandConstant('{app}\ArrayReader.exe'));
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  // ZH: 升级或修复直接进入安装位置等选项，不再多停一页品牌欢迎；全新安装保留品牌首屏。静默安装不受影响。
  // EN: Upgrade/repair goes straight to the relevant options instead of an extra brand welcome; a fresh install keeps the brand welcome. Silent installs are unaffected.
  Result := (PageID = wpWelcome) and IsUpgrade;
end;

procedure RestoreTasksLayoutFromBaseline;
begin
  // ZH: 仅在说明文字极端到无法保留最小任务列表时回退到原生短提示与基准几何，绝不越界或覆盖。
  // EN: Only when extremely long note text cannot leave the minimum task-list height, fall back to the native short instruction and baseline geometry; never overflow or overlap.
  OptionsNote.Caption := NativeTasksLabel;
  WizardForm.AdjustLabelHeight(OptionsNote);
  WizardForm.TasksList.Top := TasksListBaseTop;
  WizardForm.TasksList.Height := TasksListBaseHeight;
end;

procedure UpdateTasksNote;
var
  NewTop: Integer;
  NewHeight: Integer;
begin
  if IsUpgrade then
    OptionsNote.Caption := CustomMessage('OptionsUpgradeNote')
  else
    OptionsNote.Caption := CustomMessage('LanguageAppNote') + ' ' + CustomMessage('OptionsDesktopNote');
  // ZH: 复用页面现有顶部说明标签（OptionsNote 是它的别名）；用 Inno 原生文字高度测量后，从基准值一次性计算列表位置/高度，避免累计缩短。
  // EN: Reuse the existing top description label (OptionsNote aliases it); measure native text height and compute task-list top/height from captured baselines once, avoiding cumulative shrinking.
  WizardForm.AdjustLabelHeight(OptionsNote);
  NewTop := TasksListBaseTop + (OptionsNote.Height - NoteBaseHeight);
  NewHeight := TasksListBaseHeight - (OptionsNote.Height - NoteBaseHeight);
  // ZH: 保证说明与列表不重叠、列表保留最小可用高度、底部不超出父页面可用高。
  // EN: Guarantee the note and list do not overlap, the list keeps a usable minimum height, and its bottom stays inside the parent page.
  if (NewHeight < ScaleY(48)) or (NewTop < OptionsNote.Top + OptionsNote.Height) or
     (NewTop + NewHeight > WizardForm.SelectTasksPage.ClientHeight) then
  begin
    RestoreTasksLayoutFromBaseline;
    Exit;
  end;
  WizardForm.TasksList.Top := NewTop;
  WizardForm.TasksList.Height := NewHeight;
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
  // ZH: 选项页不新建控件：OptionsNote 直接指向向导原生顶部说明标签，并记录原生布局基准供每次重算。
  // EN: No new control on the options page: OptionsNote points at the wizard native top description label, and its native baseline geometry is recorded for every recalculation.
  OptionsNote := WizardForm.SelectTasksLabel;
  NativeTasksLabel := OptionsNote.Caption;
  NoteBaseHeight := OptionsNote.Height;
  TasksListBaseTop := WizardForm.TasksList.Top;
  TasksListBaseHeight := WizardForm.TasksList.Height;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpSelectTasks then
  begin
    // ZH: 目标目录不是升级时取消可能残留的改语言勾选；再回到已有安装时保持未勾选，摘要自然正确。
    // EN: When the destination is not an upgrade clear any leftover change-language check; returning to an existing install then starts unchecked and the summary stays truthful.
    if not IsUpgrade then
      WizardSelectTasks('!changelanguage');
    UpdateTasksNote();
  end;
  if CurPageID = wpFinished then
    UpdateFinishedText();
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  Lines: String;
begin
  // ZH: 只显示能确定的信息：目标版本、最终目录、快捷方式和语言处理；不显示未知的当前版本或当前语言。
  // EN: Show only what is known: target version, final folder, shortcut and language handling; never an unknown current version or language.
  Lines := 'ArrayReader {#ARRAYREADER_VERSION}' + NewLine + NewLine;
  if IsUpgrade then
    Lines := Lines + CustomMessage('SummaryModeLabel') + CustomMessage('SummaryModeUpgrade') + NewLine
  else
    Lines := Lines + CustomMessage('SummaryModeLabel') + CustomMessage('SummaryModeFresh') + NewLine;
  Lines := Lines + FmtMessage(CustomMessage('SummaryTargetLine'), [WizardDirValue]) + NewLine;
  if WizardIsTaskSelected('desktopicon') then
    Lines := Lines + CustomMessage('SummaryShortcutLabel') + CustomMessage('SummaryShortcutDesktop') + NewLine
  else
    Lines := Lines + CustomMessage('SummaryShortcutLabel') + CustomMessage('SummaryShortcutStart') + NewLine;
  if IsUpgrade then
  begin
    if WizardIsTaskSelected('changelanguage') then
      Lines := Lines + CustomMessage('SummaryLanguageLabel') + CustomMessage('SummaryLangUpgradeChange') + NewLine
    else
      Lines := Lines + CustomMessage('SummaryLanguageLabel') + CustomMessage('SummaryLangUpgradeKeep') + NewLine;
  end
  else
    Lines := Lines + CustomMessage('SummaryLanguageLabel') + CustomMessage('SummaryLangFresh') + NewLine;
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
begin
  FrozenUpgrade := IsUpgrade();
  UpgradeStateFrozen := True;
end;

function TryWriteLanguageFile(const DataDir, Name, Code, FailMessage: String): Boolean;
begin
  Result := SaveStringToFile(DataDir + '\' + Name, Code + #13#10, False);
  if not Result then
    MsgBox(FmtMessage(FailMessage, [Name]), mbError, MB_OK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  DataDir: String;
  Code: String;
begin
  // ZH: ssInstall 在文件复制前调用（Ready 页之后，{app} 已按用户最终选择）。
  // EN: ssInstall runs before files are copied (after the Ready page, with the final chosen {app}).
  if CurStep = ssInstall then
  begin
    FreezeUpgradeState();
    exit;
  end;
  if CurStep <> ssPostInstall then exit;
  if not UpgradeStateFrozen then
    FreezeUpgradeState();
  DataDir := ExpandConstant('{localappdata}\ArrayLab\ArrayReader');
  ForceDirectories(DataDir);
  Code := LanguageCode();
  // ZH: 全新安装：写一次性安装语言意向（即使“暂不启动”，以后从快捷方式首开仍生效）。
  // EN: Fresh install: write one-shot install language intent (effective later from a shortcut even after "do not launch now").
  if (not FrozenUpgrade) then
    TryWriteLanguageFile(DataDir, 'install_language.txt', Code, CustomMessage('LanguageWriteFailed'));
  // ZH: 升级/修复默认不写语言文件；只有用户明确勾选任务，才写一次性 override，并用专属失败提示。
  // EN: Upgrade/repair writes no language file by default; only the explicit checked task writes a one-shot override with its own failure message.
  if FrozenUpgrade and WizardIsTaskSelected('changelanguage') then
    TryWriteLanguageFile(DataDir, 'language_override.txt', Code, CustomMessage('LanguageWriteFailedUpgrade'));
end;
