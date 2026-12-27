# ZH: 双语03 安装向导编译入口（本轮不运行 ISCC）。版本/输入/输出必填；路径冲突在任何写入前拒绝。
# EN: bilingual03 installer build entry (ISCC not run in this round). version/input/output mandatory; path conflicts refuse before any write.
param(
    [Parameter(Mandatory=$true)][string]$Version,
    [Parameter(Mandatory=$true)][string]$InputDir,
    [Parameter(Mandatory=$true)][string]$OutputDir,
    [string]$Iscc = '',
    [string]$EvidenceDir = ''
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Split-Path -Parent $here
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONUTF8='1'

$planArgs = @('installer', '--version', $Version, '--input-dir', $InputDir, '--output-dir', $OutputDir)
if ($EvidenceDir) { $planArgs += @('--evidence-dir', $EvidenceDir) }
$planText = & python -B (Join-Path $src 'tools\build_paths.py') @planArgs
if ($LASTEXITCODE -ne 0) { throw "path conflict or existing installer output: $($planText -join ' ')" }
$plan = (($planText -join [Environment]::NewLine) | ConvertFrom-Json)
$inputPath = $plan.input; $outPath = $plan.output; $EvidenceDir = $plan.evidence
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
$plan | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $EvidenceDir 'installer_path_plan.json') -Encoding utf8

$report = Join-Path $EvidenceDir 'installer_input_validation.json'
& python -B (Join-Path $src 'tools\validate_build_input.py') --version $Version --input-dir $inputPath --json-out $report
if ($LASTEXITCODE -ne 0) { throw "candidate input validation failed (see $report)" }
if (-not $Iscc) { $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue; if ($cmd) { $Iscc = $cmd.Source } }
if (-not $Iscc) { throw 'ISCC not found; pass -Iscc <path to ISCC.exe>' }
& $Iscc "/DARRAYREADER_VERSION=$Version" "/DARRAYREADER_INPUT_DIR=$inputPath" "/DARRAYREADER_OUTPUT_DIR=$outPath" (Join-Path $here 'ArrayReader.iss')
if ($LASTEXITCODE -ne 0) { throw 'ISCC failed' }
if (-not (Test-Path -LiteralPath $plan.setup)) { throw "ISCC reported success but setup missing: $($plan.setup)" }
