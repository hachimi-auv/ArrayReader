# Run locally on Windows from a Python environment with PySide6 and PyInstaller.
$ErrorActionPreference = 'Stop'
$kit = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").Path
$hostPath = Split-Path -Path $PSScriptRoot
$dist = Join-Path $kit '09_发布\上位机\预览版'
$work = Join-Path ([System.IO.Path]::GetTempPath()) ('array-preview-' + [guid]::NewGuid().ToString('N'))
New-Item -Path $work -ItemType Directory | Out-Null
if (Test-Path -LiteralPath "$dist\ArrayReader-Preview") { throw '请先归档已有预览版，避免覆盖。' }
$files = @('01_通用上位机\主题\*.json','03_板卡\L1\V1-mini\board.json','03_板卡\SIM\*.json','04_读出方案\*.json','05_配置组合\*.json','02_通信与协议\examples\profiles\*.json')
$opt = @()
foreach ($glob in $files) {
    $folder = Split-Path -Path $glob
    foreach ($file in (Get-ChildItem -Path (Join-Path $kit $glob) -File)) {
        $opt += @('--add-data',($file.FullName + ':' + $folder))
    }
}
python -B -m PyInstaller --log-level WARN --windowed --onedir --noupx --name ArrayReader-Preview --specpath $work --workpath $work --distpath $dist @opt "$PSScriptRoot\preview.py"
if ($LASTEXITCODE -ne 0) {throw '构建失败。'}
$exe = Join-Path $dist 'ArrayReader-Preview\ArrayReader-Preview.exe'
$result = Start-Process -FilePath $exe -ArgumentList '--self-check' -Wait -PassThru -WindowStyle Hidden
if ($result.ExitCode -ne 0) {throw '离线自检失败。'}
Get-FileHash -LiteralPath $exe
