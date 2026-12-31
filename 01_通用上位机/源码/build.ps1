# ZH: ArrayReader 构建打包入口（双语02 后）。版本 / 输入目录 / 输出目录都是独立必填参数；
# EN: ArrayReader build/packaging entry (post bilingual02). version / input dir / output dir are independent mandatory parameters.
# ZH: 不再偷偷使用 dist 或 09_发布\上位机\1.0.0 的旧包；先校验候选输入，缺失即拒绝。
# EN: No implicit legacy dist or 09_发布\上位机\1.0.0 default; the candidate input is validated first and missing pieces reject.
# ZH: 本脚本不调用 PyInstaller：输入目录应是另行锁定工具链构建出的 onedir 候选（含 ArrayReader.exe / _internal）。
# EN: This script does not invoke PyInstaller: InputDir is the onedir candidate built by the separately pinned toolchain.
param(
    [Parameter(Mandatory=$true)][string]$Version,
    [Parameter(Mandatory=$true)][string]$InputDir,
    [Parameter(Mandatory=$true)][string]$OutputDir,
    [switch]$SkipTests,
    [string]$EvidenceDir = ''
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = (Resolve-Path -LiteralPath (Join-Path $here '..\..')).Path
$env:PYTHONIOENCODING = 'utf-8'; $env:PYTHONUTF8 = '1'

# ZH: 纯路径规划先于任何写入：规范化/联接解析/大小写/父子嵌套/已有输出与 ZIP 全部拒绝。
# EN: Pure path planning runs before ANY write: canonicalize, resolve junctions, reject case/parent-child and existing output/ZIP.
$planArgs = @('bundle', '--version', $Version, '--input-dir', $InputDir, '--output-dir', $OutputDir)
if ($EvidenceDir) { $planArgs += @('--evidence-dir', $EvidenceDir) }
$planText = & python -B (Join-Path $here 'tools\build_paths.py') @planArgs
if ($LASTEXITCODE -ne 0) { throw "path conflict or existing output: $($planText -join ' ')" }
$plan = (($planText -join [Environment]::NewLine) | ConvertFrom-Json)
$inputPath = $plan.input
$outPath = $plan.output
$stage = $plan.stage
$zip = $plan.zip
$EvidenceDir = $plan.evidence

# Planner passed: only now is creating the evidence dir (and later output) safe.
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
$plan | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $EvidenceDir 'build_path_plan.json') -Encoding utf8

# Validate candidate content before creating the payload directory.
$report = Join-Path $EvidenceDir 'build_input_validation.json'
& python -B (Join-Path $here 'tools\validate_build_input.py') --version $Version --input-dir $inputPath --json-out $report
if ($LASTEXITCODE -ne 0) { throw "candidate input validation failed (see $report)" }

if (-not $SkipTests) {
    Write-Host '== source self-check =='
    $srcReport = Join-Path $EvidenceDir 'selfcheck_source.json'
    $saved = $env:ARRAYREADER_SELFCHECK_REPORT
    $env:ARRAYREADER_SELFCHECK_REPORT = $srcReport
    & python -B (Join-Path $here 'main.py') --self-check
    if ($LASTEXITCODE -ne 0) { throw 'source self-check failed' }
    $env:ARRAYREADER_SELFCHECK_REPORT = $saved
}

if (Test-Path -LiteralPath $stage) { throw "existing stage refused: $stage" }
New-Item -ItemType Directory -Force -Path $outPath | Out-Null
Copy-Item -LiteralPath $inputPath -Destination $stage -Recurse
New-Item -ItemType Directory -Force -Path (Join-Path $stage '手册') | Out-Null
Copy-Item -Path (Join-Path $root '10_用户手册\*.md') -Destination (Join-Path $stage '手册')
Copy-Item -LiteralPath (Join-Path $root '10_用户手册\帮助索引.json') -Destination (Join-Path $stage '手册') -Force
Copy-Item -LiteralPath (Join-Path $root '10_用户手册\en-US') -Destination (Join-Path $stage '手册\en-US') -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root '10_用户手册\en-US\software.md') -Destination (Join-Path $stage 'README_EN.md') -Force
Copy-Item -Path (Join-Path $root '10_用户手册\01_软件使用说明.md') -Destination (Join-Path $stage '使用说明.md') -Force
Copy-Item -LiteralPath (Join-Path $root '10_用户手册\03_更新接线与现场提示.md') -Destination (Join-Path $stage '更新接线与现场提示.md') -Force

$exe = Join-Path $stage 'ArrayReader.exe'
$manifest = [ordered]@{
    product = 'ArrayReader'; version = $Version; batch = '1.3.0实测反馈01 修复（复修01/02）+ 工作台01 主验收复修 + 安装器越界01 修复'
    built_utc = [DateTime]::UtcNow.ToString('o')
    python = (& python -c "import platform;print(platform.python_version())").Trim()
    qt = '6.12.0'; pyside = '6.12.0'; numpy = '2.5.3'; pyserial = '3.5'
    cryptography = '51.0.1'; openpyxl = '3.1.5'; pyinstaller = '6.22.3'
    exe_sha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()
    archive = "ArrayReader-$Version-win-x64.zip"
    languages = @('zh-CN','en-US')
    installer_source = '01_通用上位机\源码\installer\ArrayReader.iss（安装器由 build_installer.ps1 另行构建）'
}
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $stage '版本清单.json') -Encoding utf8

$quick = @"
ArrayReader $Version（1.3.0 实测反馈01 修复 · 工作台01 主验收复修 · 安装器越界01 修复 · 正式版）· Windows x64

1. 请先完整解压本 ZIP（保留 ArrayReader.exe 同级的 _internal 目录）。
2. 双击 ArrayReader.exe。首次启动有 离线体验 / 连接设备 / 打开记录 / 帮助；可在欢迎页切换 简体中文 / English。
3. 无硬件时：离线体验 → 选择“模拟 · 非实测”的 L1 → 开始；或在演示区打开三份离线样例。
4. Ctrl+Shift+P 命令面板：搜索 设置 · 语言 / Language；Ctrl+B 侧栏；Ctrl+J 输出；F1 帮助。
5. 常用入口：采集设置（侧栏下）→ 开始/停止；记录 → 回到“记录与回放”打开目录并导出 CSV。
6. 固件中心默认未配置更新源；L1 仅查看与下载，真实写入关闭。
7. 自检：ArrayReader.exe --self-check（退出码 0 通过）。
8. 详细说明见 使用说明.md 与 手册\ 目录。
"@
Set-Content -LiteralPath (Join-Path $stage '先读我_运行说明.txt') -Value $quick -Encoding utf8

if (Test-Path -LiteralPath $zip) { throw "existing zip refused: $zip" }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)
$zipHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower()
$exeHash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()
Set-Content -LiteralPath (Join-Path $outPath 'SHA256SUMS.txt') -Encoding utf8 -Value @(
    "$zipHash  ArrayReader-$Version-win-x64.zip",
    "$exeHash  ArrayReader-$Version-win-x64/ArrayReader.exe"
)
Write-Host "ZIP: $zip"
Write-Host "SHA256: $zipHash"
