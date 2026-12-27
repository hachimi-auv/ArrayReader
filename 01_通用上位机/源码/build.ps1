# ArrayReader 1.0.0 build script (Windows x64).
# Requires: Python 3.13 x64 + requirements.lock.txt packages.
param(
    [switch]$SkipTests,
    [string]$EvidenceDir = ''
)

$ErrorActionPreference = 'Continue'  # PS5.1 native stderr is not a terminating error; check $LASTEXITCODE explicitly
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = (Resolve-Path -LiteralPath (Join-Path $here '..\..')).Path
$version = '1.0.0'
$release = Join-Path $root "09_发布\上位机\$version"
$stage = Join-Path $release "ArrayReader-$version-win-x64"
$zip = Join-Path $release "ArrayReader-$version-win-x64.zip"
$dist = Join-Path $here 'dist'
$work = Join-Path $here 'build'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
if (-not $EvidenceDir) { $EvidenceDir = Join-Path $root '08_验证\待复验\双端01\host' }
New-Item -ItemType Directory -Force -Path (Join-Path $EvidenceDir 'logs') | Out-Null
if (-not $env:ARRAYREADER_SELFCHECK_REPORT) {
    $env:ARRAYREADER_SELFCHECK_REPORT = Join-Path $EvidenceDir 'logs\selfcheck_packaged.json'
}

if (-not $SkipTests) {
    Write-Host '== source self-check =='
    $srcReport = Join-Path $EvidenceDir 'logs\selfcheck_source.json'
    $saved = $env:ARRAYREADER_SELFCHECK_REPORT
    $env:ARRAYREADER_SELFCHECK_REPORT = $srcReport
    & python -B (Join-Path $here 'main.py') --self-check
    if ($LASTEXITCODE -ne 0) { throw 'source self-check failed' }
    $env:ARRAYREADER_SELFCHECK_REPORT = $saved
}

Push-Location $here
try {
    Write-Host '== PyInstaller =='
    if (Test-Path -LiteralPath $dist) { Remove-Item -LiteralPath $dist -Recurse -Force }
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
    & python -B -m PyInstaller --noconfirm --clean --distpath $dist --workpath $work ArrayReader.spec
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
} finally { Pop-Location }

$exe = Join-Path $dist 'ArrayReader\ArrayReader.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw "missing $exe" }

Write-Host '== packaged self-check =='
$vout = Join-Path $EvidenceDir 'logs\packaged_version.txt'
$vp = Start-Process -FilePath $exe -ArgumentList @('--version','--version-out', ('"' + $vout + '"')) -Wait -PassThru -WindowStyle Hidden
if ($vp.ExitCode -ne 0) { throw "packaged --version exit $($vp.ExitCode)" }
$check = Start-Process -FilePath $exe -ArgumentList '--self-check' -Wait -PassThru -WindowStyle Hidden
Write-Host "packaged self-check exit code: $($check.ExitCode)"
if ($check.ExitCode -ne 0) { throw 'packaged self-check failed' }

Write-Host '== staging =='
New-Item -ItemType Directory -Force -Path $release | Out-Null
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
Copy-Item -LiteralPath (Join-Path $dist 'ArrayReader') -Destination $stage -Recurse
New-Item -ItemType Directory -Force -Path (Join-Path $stage '手册') | Out-Null
Copy-Item -Path (Join-Path $root '10_用户手册\*.md') -Destination (Join-Path $stage '手册')
Copy-Item -LiteralPath (Join-Path $root '10_用户手册\帮助索引.json') -Destination (Join-Path $stage '手册') -Force
Copy-Item -Path (Join-Path $root '10_用户手册\01_软件使用说明.md') -Destination (Join-Path $stage '使用说明.md') -Force
Copy-Item -LiteralPath (Join-Path $root '10_用户手册\03_更新接线与现场提示.md') -Destination (Join-Path $stage '更新接线与现场提示.md') -Force

$manifest = [ordered]@{
    product = 'ArrayReader'; version = $version; batch = '双端01'
    built_utc = [DateTime]::UtcNow.ToString('o')
    python = (& python -c "import platform;print(platform.python_version())").Trim()
    qt = '6.12.0'; pyside = '6.12.0'; numpy = '2.5.3'; pyserial = '3.5'
    cryptography = '51.0.1'; openpyxl = '3.1.5'; pyinstaller = '6.22.3'
    exe_sha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()
    archive = "ArrayReader-$version-win-x64.zip"
    trust = 'production trust store empty; test source isolated in evidence only'
    note = '离线验证版；未做实板验收；L1 真实写入关闭'
}
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $stage '版本清单.json') -Encoding utf8

$quick = @"
ArrayReader 1.0.0（双端01 候选）· Windows x64

1. 请先完整解压本 ZIP（保留 ArrayReader.exe 同级的 _internal 目录）。
2. 双击 ArrayReader.exe。首次启动有 离线体验 / 连接设备 / 打开记录 / 帮助。
3. 无硬件时：离线体验 → 选择“模拟 · 非实测”的 L1 → 开始；或在演示区打开三份离线样例。
4. Ctrl+K 再 Ctrl+T 主题；Ctrl+Shift+P 命令面板；Ctrl+B 侧栏；Ctrl+J 输出；F1 帮助。
5. 常用入口：采集设置（侧栏下）→ 开始/停止；记录 → 回到“记录与回放”打开目录并导出 CSV。
6. 固件中心默认未配置更新源；L1 仅查看与下载，真实写入关闭。
7. 自检：ArrayReader.exe --self-check（退出码 0 通过；报告在 AppLocalDataLocation\ArrayLab\ArrayReader\selfcheck_report.json）。
8. 详细说明见 使用说明.md 与 手册\ 目录。

本包是离线验证候选，不是实板验收版。模拟数据会始终标为“模拟 · 非实测”。
"@
Set-Content -LiteralPath (Join-Path $stage '先读我_运行说明.txt') -Value $quick -Encoding utf8

Write-Host '== zip =='
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)

$zipHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower()
$exeHash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()
$hashTxt = @(
    "$zipHash  ArrayReader-$version-win-x64.zip",
    "$exeHash  ArrayReader-1.0.0-win-x64/ArrayReader.exe",
    "build_utc: $([DateTime]::UtcNow.ToString('o'))"
)
Set-Content -LiteralPath (Join-Path $release 'SHA256SUMS.txt') -Value $hashTxt -Encoding utf8
Copy-Item -LiteralPath (Join-Path $here '..\..\10_用户手册\01_软件使用说明.md') -Destination (Join-Path $release '运行说明.md') -Force
Write-Host "ZIP: $zip"
Write-Host "SHA256: $zipHash"
Write-Host "EXE SHA256: $exeHash"
