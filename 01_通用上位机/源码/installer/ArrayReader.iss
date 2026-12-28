; ZH: ArrayReader Windows 安装向导源码（Inno Setup 6）。当前阶段只做静态检查，不生成安装包。
; EN: ArrayReader Windows installer wizard source (Inno Setup 6). Static checks only; no installer is built in this round.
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
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
SetupIconFile=..\assets\brand\ArrayReader.ico
; ZH: 语言选择对话框出现在许可、路径、快捷方式等欢迎/任务正文之前。
; EN: The language dialog appears before the license/path/shortcut welcome and task pages.
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage
UninstallDisplayIcon={app}\ArrayReader.exe
UsePreviousAppDir=yes
UsePreviousGroup=yes
; ZH: 不继承上次安装的附加任务选择 → 桌面快捷方式每次默认不勾选，避免升级时被旧记录误勾选。
; EN: Do not inherit previous task selections -> the desktop shortcut starts unchecked on every install instead of being restored from old state.
UsePreviousTasks=no

[Languages]
; ZH: 使用 Inno Setup 自带的标准语言文件；自定义文案见下方 [CustomMessages]。
; EN: Use Inno Setup's bundled standard language files; custom strings are below in [CustomMessages].
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
chinesesimplified.LanguageAppNote=应用界面语言将可在首次启动的“语言 / Language”按钮或命令面板随时切换。
english.LanguageAppNote=The interface language can be changed later from the welcome page Language / 语言 buttons or the command palette.
chinesesimplified.ChangeLanguageTask=同时修改应用界面语言为本次安装选择的语言
english.ChangeLanguageTask=Also change the application interface language to this setup language
chinesesimplified.LaunchApplication=启动 ArrayReader
english.LaunchApplication=Launch ArrayReader
chinesesimplified.LanguageWriteFailed=无法写入安装语言文件 %1；首次启动将按系统语言回退。
english.LanguageWriteFailed=Could not write the installation language file %1; the first start will fall back to the system language.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
; ZH: 升级/修复时默认不勾选 → 不改动已选应用语言；勾选才写 language_override.txt。
; EN: Unchecked by default on upgrade/repair → keep the chosen application language; checking writes language_override.txt.
Name: "changelanguage"; Description: "{cm:ChangeLanguageTask}"; Flags: unchecked; Check: IsUpgrade

[Files]
; ZH: 输入是 build_installer.ps1 先用 validate_build_input 校验过的候选目录。
; EN: Input is the candidate folder validated by validate_build_input through build_installer.ps1.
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

function IsUpgrade: Boolean;
begin
  // ZH: 仅用于任务页显示（复制前）。安装阶段用冻结值 FrozenUpgrade。 | EN: task-page display only (pre-copy); install steps use FrozenUpgrade.
  Result := FileExists(ExpandConstant('{app}\ArrayReader.exe'));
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

function TryWriteLanguageFile(const DataDir, Name, Code: String): Boolean;
begin
  Result := SaveStringToFile(DataDir + '\' + Name, Code + #13#10, False);
  if not Result then
    MsgBox(FmtMessage(CustomMessage('LanguageWriteFailed'), [Name]), mbError, MB_OK);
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
    TryWriteLanguageFile(DataDir, 'install_language.txt', Code);
  // ZH: 升级/修复默认不写语言文件；只有用户明确勾选任务，才写一次性 override。
  // EN: Upgrade/repair writes no language file by default; only the explicit checked task writes a one-shot override.
  if FrozenUpgrade and WizardIsTaskSelected('changelanguage') then
    TryWriteLanguageFile(DataDir, 'language_override.txt', Code);
end;
