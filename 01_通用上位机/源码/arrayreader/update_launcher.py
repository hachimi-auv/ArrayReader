"""ZH: 独立于安装目录的本机更新启动器：在用户数据目录生成固定 PowerShell 脚本与 JSON 参数列表（禁止 shell 字符串拼接/任意链接/目录扫描），等待原 PID 真正退出后以交互方式（无任何静默参数）仅启动一次已核验安装器；失败写日志、状态与可见提示并给出恢复路径。
EN: Local update launcher independent of the install directory: writes a fixed PowerShell script and JSON argument file in the user data directory (no shell string concatenation, arbitrary links or directory scanning), waits for the original PID to truly exit, then launches the verified installer interactively (no silent arguments) exactly once; failures write a log/state and a visible prompt with a recovery path.

ZH: PowerShell 失败时用 WScript.Shell.Popup 显示中英提示；Python 侧启动失败时用 MessageBoxW 并在异常中带 .log_path/.recovery_path。测试可注入 spawn/notify，流程不执行真实安装器。
EN: The PowerShell script shows a bilingual WScript.Shell.Popup on failure; Python-side spawn failures use MessageBoxW and attach .log_path/.recovery_path to HandoffError. Tests may inject spawn/notify and never execute a real installer.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import update_handoff as H
from .version import APP_NAME

LAUNCHER_SCHEMA = 2
LAUNCHER_SCHEMA_LEGACY = 1
LAUNCHER_KIND = "arrayreader.update.launcher"
LAUNCHER_STATE_KIND = "arrayreader.update.launcher.state"
LAUNCHER_LOCK_KIND = "arrayreader.update.launcher.lock"
LAUNCH_MODE = "interactive_no_args"
SCRIPT_NAME = "ArrayReader_UpdateHandoff.ps1"
CONFIG_NAME = "ArrayReader_UpdateHandoff.args.json"
STATE_NAME = "ArrayReader_UpdateHandoff.state.json"
LOCK_NAME = "ArrayReader_UpdateHandoff.lock"
LOG_NAME = "ArrayReader_UpdateHandoff.log"
# ZH: 每次交接独立的取消信号与启动器确认（按 launch_token 命名，位于同一交接根目录；不依赖可被只读占用而无法原子替换的 lock/state）。 EN: Per-attempt cancellation signal and launcher acknowledgement (named by launch_token inside the same handoff root; independent of lock/state that may be read-only and un-replaceable).
CANCEL_SIGNAL_PREFIX = "ArrayReader_UpdateHandoff.cancel."
CANCEL_ACK_PREFIX = "ArrayReader_UpdateHandoff.cancel_ack."
CANCEL_SIGNAL_KIND = "arrayreader.update.launcher.cancel"
CANCEL_ACK_KIND = "arrayreader.update.launcher.cancel_ack"
ACTIVE_STATE_GRACE_SECONDS = 15.0
CONFIRM_TIMEOUT_SECONDS = 3.0
# ZH: 可信就绪状态（必须先完成初始化、验签缓存并写入 waiting；installer_started 等后续阶段亦表示已过 waiting）。starting/缺失/旧代/失败/取消/矛盾均不授权退出。 EN: Trusted readiness statuses (initialization and installer verification complete with waiting written; later installer_* stages imply waiting passed). starting/missing/old-generation/failed/cancelled/contradictory records never authorise exit.
LAUNCHER_READY_STATUSES = ("waiting", "installer_started", "installer_finished", "installer_exited", "completed")
LAUNCHER_FAILED_STATUSES = ("failed", "installer_monitor_failed")
LAUNCHER_CANCELLED_STATUSES = ("cancelled", "canceled")
HANDOFF_ARCHIVE_DIR = "archive"
HANDOFF_GATE_WAIT_SECONDS = 2.0
HANDOFF_UNCERTAIN_CODES = (
    "handoff_uncertain", "handoff_record_unreadable", "handoff_state_corrupt",
    "handoff_state_missing", "handoff_lock_corrupt", "handoff_access_denied",
    "handoff_unknown_status", "handoff_path_mismatch",
)
PS_SCRIPT_TEMPLATE = r"""# ArrayReader update handoff launcher (fixed script; every value comes from the JSON config).
# ZH: ArrayReader 更新交接启动器：固定脚本，所有参数来自 JSON 配置；不拼接命令字符串、不扫描目录、不按进程名结束进程。
param(
    [Parameter(Mandatory = $true)][string]$ConfigPath
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$script:Config = $null
$script:StatePath = ''
$script:LockPath = ''
$script:LogPath = ''
$script:RecoveryPath = ''
$script:PromptEnabled = $true
$script:TimeoutSeconds = 45.0
$script:LaunchToken = ''
$script:MutexName = ''
$script:Mutex = $null
$script:InstallerStarted = $false
$script:CancelPath = ''
$script:CancelAckPath = ''
$proc = $null
$job = [IntPtr]::Zero
$jobReady = $false
$script:MonitorCreateUtc = ''
$script:MonitorExe = ''
try { $script:MonitorCreateUtc = (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ') } catch { }
try { $script:MonitorExe = [System.Diagnostics.Process]::GetCurrentProcess().MainModule.FileName } catch { }

function Write-Log {
    param([string]$Message)
    try {
        if (-not $script:LogPath) { return }
        $dir = [System.IO.Path]::GetDirectoryName($script:LogPath)
        if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        $line = ('[{0}] {1}' -f (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ'), $Message)
        [System.IO.File]::AppendAllText($script:LogPath, $line + [Environment]::NewLine, (New-Object System.Text.UTF8Encoding($true)))
    } catch { }
}

function Show-Failure {
    param([string]$Message)
    if (-not $script:PromptEnabled) { return }
    $text = @"
ArrayReader 更新未能继续，安装器未启动。
$Message
请先关闭 ArrayReader 后手动运行已核验的安装器：
$($script:RecoveryPath)
日志：$($script:LogPath)

ArrayReader update could not continue; the installer was not started.
$Message
Close ArrayReader and run the verified installer manually:
$($script:RecoveryPath)
Log: $($script:LogPath)
"@
    try { (New-Object -ComObject WScript.Shell).Popup($text, 0, 'ArrayReader 更新 / Update', 16) | Out-Null } catch { }
}

function Test-Ownership {
    # ZH: 写入前核对状态与锁中的 launch_token；旧任务或旧进程晚到时拒绝写入，避免污染新任务。 EN: Verify launch_token in state/lock before writes; late old tasks/processes refuse to write so a new task is never polluted.
    if ([string]::IsNullOrWhiteSpace($script:LaunchToken)) { return $false }
    $seen = 0
    foreach ($p in @($script:StatePath, $script:LockPath)) {
        if ([string]::IsNullOrWhiteSpace($p)) { continue }
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { continue }
        $seen++
        try {
            $doc = [System.IO.File]::ReadAllText($p, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
            if ([string]$doc.launch_token -ne $script:LaunchToken) { return $false }
        } catch { return $false }
    }
    return ($seen -gt 0)
}

function Write-CancelAck {
    # ZH: 向本代取消确认文件写入“已观察到撤回且安装器未启动”；独立于可能被占用的 lock/state。 EN: Write this generation's cancellation acknowledgement ("withdrawal observed; installer not started"), independent of a possibly held lock/state.
    param([string]$Reason = 'cancelled_by_owner')
    if ([string]::IsNullOrWhiteSpace($script:CancelAckPath)) { return $false }
    try {
        $ack = [ordered]@{
            schema = 1
            kind = 'arrayreader.update.launcher.cancel_ack'
            identity = [string]$script:Config.identity
            launch_token = $script:LaunchToken
            launcher_pid = $PID
            monitor_pid = $PID
            original_pid = [int]$script:Config.original_pid
            status = 'cancelled'
            installer_started = [bool]$script:InstallerStarted
            reason = $Reason
            ack_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
            log_path = $script:LogPath
        }
        $json = $ack | ConvertTo-Json -Depth 5 -Compress
        $tmp = $script:CancelAckPath + '.tmp-' + $PID
        [System.IO.File]::WriteAllText($tmp, $json, (New-Object System.Text.UTF8Encoding($false)))
        $ok = $false
        for ($i = 0; $i -lt 8; $i++) {
            try { Move-Item -LiteralPath $tmp -Destination $script:CancelAckPath -Force -ErrorAction Stop; $ok = $true; break } catch { Start-Sleep -Milliseconds 25 }
        }
        if (-not $ok) { try { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue } catch { } }
        return $ok
    } catch {
        Write-Log ('cancel ack write failed: ' + $_.Exception.Message)
        return $false
    }
}

function Test-Cancelled {
    # ZH: 先查每次交接独立的取消信号文件（不依赖可被占用的 lock），再兼容旧 lock cancel_token。信号存在但损坏/不一致/不可读时保守按已撤回处理，宁可本次不安装。 EN: Check the per-attempt cancellation signal file first (independent of a potentially held lock), then keep legacy lock cancel_token compatibility. If the signal exists but is corrupt/inconsistent/unreadable, treat it conservatively as cancelled so this attempt never installs.
    if ([string]::IsNullOrWhiteSpace($script:LaunchToken)) { return $false }
    if (-not [string]::IsNullOrWhiteSpace($script:CancelPath)) {
        $exists = $false
        try { $exists = Test-Path -LiteralPath $script:CancelPath } catch { $exists = $true }
        if ($exists) {
            try {
                if (Test-Path -LiteralPath $script:CancelPath -PathType Container) { Write-Log 'cancel signal path is a container; treating as cancelled'; return $true }
                $cdoc = [System.IO.File]::ReadAllText($script:CancelPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
                $props = $cdoc.PSObject.Properties.Name
                if (-not ($props -contains 'launch_token')) { Write-Log 'cancel signal malformed; treating as cancelled'; return $true }
                if (([string]$cdoc.launch_token) -ne $script:LaunchToken) { Write-Log 'cancel signal token mismatch; treating as cancelled'; return $true }
                if ($props -contains 'original_pid') { if ([int]$cdoc.original_pid -ne [int]$script:Config.original_pid) { Write-Log 'cancel signal original_pid mismatch; treating as cancelled'; return $true } }
                if ($props -contains 'launcher_pid') { if ([int]$cdoc.launcher_pid -ne $PID) { Write-Log 'cancel signal launcher_pid mismatch; treating as cancelled'; return $true } }
                if ($props -contains 'identity') { if (([string]$cdoc.identity) -ne [string]$script:Config.identity) { Write-Log 'cancel signal identity mismatch; treating as cancelled'; return $true } }
                return $true
            } catch {
                Write-Log ('cancel signal unreadable; treating as cancelled: ' + $_.Exception.Message)
                return $true
            }
        }
    }
    if ([string]::IsNullOrWhiteSpace($script:LockPath)) { return $false }
    if (-not (Test-Path -LiteralPath $script:LockPath -PathType Leaf)) { return $false }
    try {
        $doc = [System.IO.File]::ReadAllText($script:LockPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
        if (-not ($doc.PSObject.Properties.Name -contains 'cancel_token')) { return $false }
        $cancel = [string]$doc.cancel_token
        if ([string]::IsNullOrWhiteSpace($cancel)) { return $false }
        return ($cancel -eq $script:LaunchToken)
    } catch { return $false }
}

function Save-State {
    param([string]$Status, [string]$Message = '', [int]$InstallerPid = 0, [string]$Code = '',
          [string]$InstallerCreateUtc = '', [object[]]$InstallerTree = @(), [bool]$JobTracking = $false)
    if (-not (Test-Ownership)) {
        Write-Log 'refusing late state write: handoff ownership changed'
        return $false
    }
    if (($Status -ne 'cancelled') -and (Test-Cancelled)) {
        Write-Log 'refusing state write after owner cancellation'
        return $false
    }
    $cfg = $script:Config
    $installerPidValue = $null
    if ($InstallerPid -gt 0) { $installerPidValue = $InstallerPid }
    $treeValue = @()
    if ($null -ne $InstallerTree) { $treeValue = @($InstallerTree) }
    $doc = [ordered]@{
        schema = 2
        kind = 'arrayreader.update.launcher.state'
        identity = [string]$cfg.identity
        installer_path = [string]$cfg.installer_path
        filename = [string]$cfg.filename
        version = [string]$cfg.version
        current_version = [string]$cfg.current_version
        channel = [string]$cfg.channel
        source = [string]$cfg.source
        asset_sha256 = [string]$cfg.expected_sha256
        bytes = [int64]$cfg.expected_bytes
        cache_dir = [string]$cfg.cache_dir
        original_pid = [int]$cfg.original_pid
        launcher_pid = $PID
        monitor_pid = $PID
        monitor_create_time_utc = $script:MonitorCreateUtc
        monitor_exe = $script:MonitorExe
        installer_pid = $installerPidValue
        installer_create_time_utc = $InstallerCreateUtc
        installer_tree = $treeValue
        job_tracking = $JobTracking
        status = $Status
        code = $Code
        message = $Message
        log_path = $script:LogPath
        recovery_path = [string]$cfg.installer_path
        app_dir = [string]$cfg.app_dir
        target_app_dir = [string]$cfg.target_app_dir
        handoff_root = [string]$cfg.handoff_root
        launch_token = $script:LaunchToken
        mutex_name = $script:MutexName
        heartbeat_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
        updated_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
    $json = $doc | ConvertTo-Json -Depth 8 -Compress
    $tmp = $script:StatePath + '.tmp-' + $PID
    [System.IO.File]::WriteAllText($tmp, $json, (New-Object System.Text.UTF8Encoding($false)))
    # ZH: 原子替换前再核对一次所有权，降低旧任务晚写竞争窗口。 EN: Re-check ownership immediately before atomic replace to narrow the late-writer window.
    if (-not (Test-Ownership)) {
        Write-Log 'refusing late state replace: handoff ownership changed'
        try { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue } catch { }
        return $false
    }
    # ZH: 另一进程（启动确认、UI 重新检测、审计）可能在读取 state 时短暂阻止替换；在所有权不变的前提下有界重试原子替换，绝不因 reader 竞争误报安装失败。 EN: Another process (launch confirmation, UI re-check, audit) may briefly hold the state file open and block replacement; retry the atomic replace boundedly while ownership is unchanged, never misreporting an install failure because of a reader race.
    $replaced = $false
    $lastError = ''
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if (-not (Test-Ownership)) {
            Write-Log 'refusing late state replace: handoff ownership changed during retry'
            try { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue } catch { }
            return $false
        }
        try {
            Move-Item -LiteralPath $tmp -Destination $script:StatePath -Force -ErrorAction Stop
            $replaced = $true
            break
        } catch {
            $lastError = $_.Exception.Message
            Start-Sleep -Milliseconds 40
        }
    }
    if (-not $replaced) {
        try { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue } catch { }
        Write-Log ('state replace failed after bounded retries: ' + $lastError)
        throw ('state replace failed after bounded retries: ' + $lastError)
    }
    return $true
}

function Fail {
    param([string]$Code, [string]$Message)
    Write-Log ('failed[{0}]: {1}' -f $Code, $Message)
    $owned = $false
    try { $owned = Save-State -Status 'failed' -Code $Code -Message $Message } catch { $owned = $false }
    if ($owned) { Show-Failure ('[{0}] {1}' -f $Code, $Message) }
}

function Get-Sha256 {
    param([string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $stream = [System.IO.File]::OpenRead($Path)
        try { $hash = $sha.ComputeHash($stream) } finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
    return ([System.BitConverter]::ToString($hash) -replace '-', '').ToLowerInvariant()
}

function Assert-Installer {
    param([string]$Path, [string]$ExpectedName, [int64]$ExpectedBytes, [string]$ExpectedSha)
    if ([string]::IsNullOrWhiteSpace($Path)) { throw 'installer path is empty' }
    if ($Path -match '^[A-Za-z][A-Za-z0-9+.-]*://') { throw 'URLs are not allowed' }
    if ($Path.IndexOfAny([char[]]@('*', '?')) -ge 0) { throw 'wildcards are not allowed' }
    if (-not [System.IO.Path]::IsPathRooted($Path)) { throw 'installer path must be absolute' }
    $leaf = [System.IO.Path]::GetFileName($Path)
    if ($leaf -ne $ExpectedName) { throw 'installer filename does not match the verified plan' }
    if (-not $leaf.ToLowerInvariant().EndsWith('.exe')) { throw 'installer must be an .exe file' }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw 'installer file is missing' }
    $item = Get-Item -LiteralPath $Path -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'installer path must not be a link' }
    if ([int64]$item.Length -ne $ExpectedBytes) { throw ('installer size mismatch: expected {0}, got {1}' -f $ExpectedBytes, $item.Length) }
    $actual = Get-Sha256 $Path
    if ($actual -ne $ExpectedSha.ToLowerInvariant()) { throw 'installer SHA-256 mismatch' }
    return $item.FullName
}

function Initialize-JobSupport {
    $jobCode = @"
using System;
using System.Runtime.InteropServices;
public static class ArrayReaderJob {
    [StructLayout(LayoutKind.Sequential)]
    public struct BASIC_ACCOUNTING {
        public long TotalUserTime;
        public long TotalKernelTime;
        public long ThisPeriodTotalUserTime;
        public long ThisPeriodTotalKernelTime;
        public uint TotalPageFaultCount;
        public uint TotalProcesses;
        public uint ActiveProcesses;
        public uint TotalTerminatedProcesses;
    }
    [StructLayout(LayoutKind.Sequential)]
    public struct PID_LIST {
        public uint NumberOfAssignedProcesses;
        public uint NumberOfProcessIdsInList;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 256)]
        public IntPtr[] ProcessIdList;
    }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);
    [DllImport("kernel32.dll", SetLastError = true, EntryPoint = "QueryInformationJobObject")]
    private static extern bool QueryAccounting(IntPtr hJob, int infoClass, out BASIC_ACCOUNTING info, uint len, IntPtr retLen);
    [DllImport("kernel32.dll", SetLastError = true, EntryPoint = "QueryInformationJobObject")]
    private static extern bool QueryPids(IntPtr hJob, int infoClass, ref PID_LIST info, uint len, IntPtr retLen);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr h);
    public static IntPtr Create() { return CreateJobObject(IntPtr.Zero, null); }
    public static bool Assign(IntPtr job, IntPtr proc) { return AssignProcessToJobObject(job, proc); }
    public static int Active(IntPtr job) {
        BASIC_ACCOUNTING info;
        if (!QueryAccounting(job, 1, out info, (uint)Marshal.SizeOf(typeof(BASIC_ACCOUNTING)), IntPtr.Zero)) { return -1; }
        return (int)info.ActiveProcesses;
    }
    public static int[] Pids(IntPtr job) {
        PID_LIST info = new PID_LIST();
        info.ProcessIdList = new IntPtr[256];
        if (!QueryPids(job, 3, ref info, (uint)Marshal.SizeOf(typeof(PID_LIST)), IntPtr.Zero)) { return new int[0]; }
        int n = (int)info.NumberOfProcessIdsInList;
        if (n < 0) { n = 0; }
        if (n > 256) { n = 256; }
        int[] result = new int[n];
        for (int i = 0; i < n; i++) { result[i] = info.ProcessIdList[i].ToInt32(); }
        return result;
    }
    public static void Close(IntPtr job) { if (job != IntPtr.Zero) { CloseHandle(job); } }
}
"@
    try {
        Add-Type -TypeDefinition $jobCode -Language CSharp -ErrorAction Stop
        return $true
    } catch {
        Write-Log ('job support unavailable: ' + $_.Exception.Message)
        return $false
    }
}

function Get-TrackedTree {
    param([hashtable]$Tracked)
    $out = @()
    foreach ($key in @($Tracked.Keys)) {
        try {
            $gp = [System.Diagnostics.Process]::GetProcessById([int]$key)
            if ($gp.HasExited) { continue }
            $ct = ''
            try { $ct = $gp.StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ') } catch { }
            $ex = [string]$Tracked[$key].exe
            if ([string]::IsNullOrWhiteSpace($ex)) {
                try { $ex = [string]$gp.MainModule.FileName } catch { }
            }
            $out += [ordered]@{ pid = [int]$key; create_time_utc = $ct; exe = $ex }
        } catch { }
    }
    return $out
}

function Add-TrackedPid {
    param([hashtable]$Tracked, [int]$ProcessId, [string]$FallbackExe = '')
    $key = [string]$ProcessId
    if ($Tracked.ContainsKey($key)) { return }
    $ex = $FallbackExe
    $ct = ''
    try {
        $gp = [System.Diagnostics.Process]::GetProcessById($ProcessId)
        try { $ct = $gp.StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ') } catch { }
        if ([string]::IsNullOrWhiteSpace($ex)) {
            try { $ex = [string]$gp.MainModule.FileName } catch { }
        }
    } catch { }
    $Tracked[$key] = @{ create = $ct; exe = $ex }
}

function Update-TrackedFromCim {
    # ZH: 仅在 Job 分配不可用时作为后备，按父 PID 追踪安装器子进程；不杀进程、不按进程名匹配。 EN: Fallback only when Job assignment is unavailable; follows installer children by parent PID, never terminates or matches by image name.
    param([hashtable]$Tracked)
    try {
        $rows = @(Get-CimInstance -ClassName Win32_Process -ErrorAction Stop | Select-Object ProcessId, ParentProcessId, ExecutablePath, CreationDate)
    } catch {
        return
    }
    $changed = $true
    $rounds = 0
    while ($changed -and $rounds -lt 8) {
        $changed = $false
        $rounds++
        foreach ($row in $rows) {
            $pidKey = [string]$row.ProcessId
            if ($Tracked.ContainsKey($pidKey)) { continue }
            $ppidKey = [string]$row.ParentProcessId
            if (-not $Tracked.ContainsKey($ppidKey)) { continue }
            $ct = ''
            try { if ($null -ne $row.CreationDate) { $ct = ([DateTime]$row.CreationDate).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ') } } catch { }
            $parentCt = [string]$Tracked[$ppidKey].create
            if ([string]::IsNullOrWhiteSpace($parentCt) -or [string]::IsNullOrWhiteSpace($ct)) {
                # ZH: 缺少创建时间时不按 WMI 父 PID 认领，避免 PID 复用把旧进程当成安装器子进程。 EN: Without creation times, do not claim by WMI parent PID; avoids PID-reuse stale processes being treated as installer children.
                continue
            }
            try {
                $pdt = [DateTime]::Parse($parentCt, [System.Globalization.CultureInfo]::InvariantCulture, [System.Globalization.DateTimeStyles]::RoundtripKind).ToUniversalTime()
                $cdt = [DateTime]::Parse($ct, [System.Globalization.CultureInfo]::InvariantCulture, [System.Globalization.DateTimeStyles]::RoundtripKind).ToUniversalTime()
                if ($cdt -lt $pdt.AddSeconds(-2)) { continue }
            } catch { continue }
            $ex = ''
            try { $ex = [string]$row.ExecutablePath } catch { }
            $Tracked[$pidKey] = @{ create = $ct; exe = $ex }
            $changed = $true
        }
    }
}

function Wait-OriginalProcess {
    param([int]$OriginalPid, [double]$TimeoutSeconds, [string]$ExpectedCreateUtc)
    if ($OriginalPid -le 0) { throw 'original pid is invalid' }
    $proc = $null
    try {
        $proc = [System.Diagnostics.Process]::GetProcessById($OriginalPid)
    } catch {
        $exists = Get-Process -Id $OriginalPid -ErrorAction SilentlyContinue
        if ($null -eq $exists) { return $true }
        throw ('cannot open original process {0}: {1}' -f $OriginalPid, $_.Exception.Message)
    }
    try {
        if ($proc.HasExited) { return $true }
        if (-not [string]::IsNullOrWhiteSpace($ExpectedCreateUtc)) {
            $parsed = $false
            $expected = [DateTime]::MinValue
            try {
                $expected = [DateTime]::Parse($ExpectedCreateUtc, [System.Globalization.CultureInfo]::InvariantCulture, [System.Globalization.DateTimeStyles]::RoundtripKind).ToUniversalTime()
                $parsed = $true
            } catch { $parsed = $false }
            if ($parsed) {
                try {
                    $actual = $proc.StartTime.ToUniversalTime()
                    if ([Math]::Abs(($actual - $expected).TotalSeconds) -gt 2.0) {
                        Write-Log 'original pid was reused by another process; treating the original as exited'
                        return $true
                    }
                } catch {
                    if ($proc.HasExited) { return $true }
                }
            }
        }
        $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
        while ($true) {
            if (Test-Cancelled) { return 'cancelled' }
            if ($proc.HasExited) { return $true }
            $remainingMs = [int][Math]::Max(0, ($deadline - [DateTime]::UtcNow).TotalMilliseconds)
            if ($remainingMs -le 0) { return $false }
            $slice = [int][Math]::Min($remainingMs, 250)
            if ($proc.WaitForExit($slice)) { return $true }
        }
    } finally {
        $proc.Dispose()
    }
}

try {
    if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) { exit 3 }
    $cfgText = [System.IO.File]::ReadAllText($ConfigPath, [System.Text.Encoding]::UTF8)
    $cfg = $cfgText | ConvertFrom-Json
    $script:Config = $cfg
    $script:StatePath = [string]$cfg.state_path
    $script:LockPath = ''
    if ($cfg.PSObject.Properties.Name -contains 'lock_path') { $script:LockPath = [string]$cfg.lock_path }
    $script:LogPath = [string]$cfg.log_path
    $script:RecoveryPath = [string]$cfg.installer_path
    $script:TimeoutSeconds = [double]$cfg.timeout_seconds
    if ($cfg.PSObject.Properties.Name -contains 'interactive_prompt') { $script:PromptEnabled = [bool]$cfg.interactive_prompt }
    if ($cfg.PSObject.Properties.Name -contains 'launch_token') { $script:LaunchToken = [string]$cfg.launch_token }
    if ($cfg.PSObject.Properties.Name -contains 'mutex_name') { $script:MutexName = [string]$cfg.mutex_name }
    if ($cfg.PSObject.Properties.Name -contains 'handoff_root') {
        $rootPath = [string]$cfg.handoff_root
        if (-not [string]::IsNullOrWhiteSpace($rootPath) -and -not [string]::IsNullOrWhiteSpace($script:LaunchToken)) {
            $script:CancelPath = Join-Path $rootPath ('ArrayReader_UpdateHandoff.cancel.' + $script:LaunchToken + '.json')
            $script:CancelAckPath = Join-Path $rootPath ('ArrayReader_UpdateHandoff.cancel_ack.' + $script:LaunchToken + '.json')
        }
    }
    if ([string]::IsNullOrWhiteSpace($script:StatePath)) { throw 'state_path is missing' }
    if ([string]::IsNullOrWhiteSpace($script:LogPath)) { throw 'log_path is missing' }
    if (([string]$cfg.schema -ne '1') -and ([string]$cfg.schema -ne '2')) { throw 'unsupported config schema' }
    if ([string]$cfg.kind -ne 'arrayreader.update.launcher') { throw 'unsupported config kind' }
    if ([string]$cfg.install_form -ne 'installer') { throw 'install form is not installer' }
    if ([string]$cfg.format -ne 'exe-installer') { throw 'installer format is not exe-installer' }
    if ([string]$cfg.mode -ne 'interactive_no_args') { throw 'unsupported launch mode' }
    # ZH: 在任何状态写入之前打开/创建同名命名互斥并持续持有到安装器进程树结束；跨实例保护不依赖文件年龄或单个 PID。 EN: Open/create the same named mutex before any state write and hold it until the installer process tree ends; cross-instance protection never relies on file age or one PID.
    if (-not [string]::IsNullOrWhiteSpace($script:MutexName)) {
        try {
            $script:Mutex = [System.Threading.Mutex]::OpenExisting($script:MutexName)
        } catch {
            try { $script:Mutex = [System.Threading.Mutex]::new($false, $script:MutexName) } catch { throw ('could not open handoff mutex: ' + $_.Exception.Message) }
        }
    }
    Write-Log ('launcher start; original_pid={0}; timeout={1}s; arguments=<empty>' -f [int]$cfg.original_pid, $script:TimeoutSeconds)
    if (Test-Cancelled) { Write-Log 'handoff cancelled before monitor initialization; installer not started'; $null = Write-CancelAck 'cancelled_before_start'; exit 0 }
    $started = Save-State -Status 'starting' -Message 'launcher started'
    if (-not $started) {
        if (Test-Cancelled) { Write-Log 'handoff cancelled before start state was saved; installer not started'; $null = Write-CancelAck 'cancelled_before_start'; exit 0 }
        throw 'handoff ownership changed before start'
    }
    if (Test-Cancelled) { Write-Log 'handoff cancelled before initialization completed; installer not started'; $null = Write-CancelAck 'cancelled_before_verification'; exit 0 }
    $null = Assert-Installer -Path ([string]$cfg.installer_path) -ExpectedName ([string]$cfg.filename) -ExpectedBytes ([int64]$cfg.expected_bytes) -ExpectedSha ([string]$cfg.expected_sha256)
    if (Test-Cancelled) { Write-Log 'handoff cancelled after installer verification; installer not started'; $null = Write-CancelAck 'cancelled_after_verification'; exit 0 }
    $waitingSaved = Save-State -Status 'waiting' -Message 'waiting for the original process to exit'
    if (-not $waitingSaved) { throw 'handoff cancelled or ownership changed before waiting' }
    Write-Log ('waiting for original pid {0} to exit' -f [int]$cfg.original_pid)
    $exited = Wait-OriginalProcess -OriginalPid ([int]$cfg.original_pid) -TimeoutSeconds $script:TimeoutSeconds -ExpectedCreateUtc ([string]$cfg.original_create_time_utc)
    if (($exited -is [string]) -and ($exited -eq 'cancelled')) {
        Write-Log 'handoff cancelled by owner before original process exit; installer not started'
        $null = Write-CancelAck 'cancelled_before_original_exit'
        exit 0
    }
    if (-not $exited) {
        if (Test-Cancelled) { Write-Log 'handoff cancelled at wait timeout; installer not started'; $null = Write-CancelAck 'cancelled_at_wait_timeout'; exit 0 }
        $msg = ('ArrayReader 原进程（PID {0}）在 {1} 秒内未退出，安装器未启动。' -f [int]$cfg.original_pid, $script:TimeoutSeconds)
        Fail 'wait_timeout' $msg
        exit 2
    }
    if (-not (Test-Ownership)) { Write-Log 'handoff ownership changed before installer start; refusing to install'; exit 0 }
    if (Test-Cancelled) { Write-Log 'handoff cancelled before installer start; refusing to install'; $null = Write-CancelAck 'cancelled_before_installer'; exit 0 }
    Write-Log ('original pid {0} exited; re-verifying installer before launch' -f [int]$cfg.original_pid)
    $installer = Assert-Installer -Path ([string]$cfg.installer_path) -ExpectedName ([string]$cfg.filename) -ExpectedBytes ([int64]$cfg.expected_bytes) -ExpectedSha ([string]$cfg.expected_sha256)
    if (-not (Test-Ownership)) { Write-Log 'handoff ownership changed after installer re-verify; refusing to install'; exit 0 }
    if (Test-Cancelled) { Write-Log 'handoff cancelled after installer re-verify; refusing to install'; $null = Write-CancelAck 'cancelled_after_installer_verify'; exit 0 }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $installer
    $psi.Arguments = ''
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = [System.IO.Path]::GetDirectoryName($installer)
    $proc = [System.Diagnostics.Process]::Start($psi)
    if ($null -eq $proc -or $proc.Id -le 0) { throw 'installer process did not start' }
    $instCreate = ''
    try { $instCreate = $proc.StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ') } catch { }
    $instExe = $installer
    try { $instExe = [string]$proc.MainModule.FileName } catch { }
    $jobReady = Initialize-JobSupport
    $jobOk = $false
    if ($jobReady) {
        try {
            $job = [ArrayReaderJob]::Create()
            if ($job -ne [IntPtr]::Zero) { $jobOk = [ArrayReaderJob]::Assign($job, $proc.Handle) }
        } catch { $jobOk = $false }
    }
    if (-not $jobOk) { Write-Log 'job object tracking unavailable; using parent-pid fallback' }
    $tracked = @{}
    $tracked[[string]$proc.Id] = @{ create = $instCreate; exe = $instExe }
    # ZH: 立即按父 PID 捕获可能在 Job 分配前就已派生的安装器子进程（例如外层 setup 转交子进程），避免 Job Active=0 时误判结束。 EN: Immediately capture children spawned before job assignment (e.g. an outer setup handing off to a child), so Job Active=0 never ends the handoff prematurely.
    Update-TrackedFromCim -Tracked $tracked
    $tree = @(Get-TrackedTree -Tracked $tracked)
    if ($tree.Count -eq 0) { $tree = @([ordered]@{ pid = [int]$proc.Id; create_time_utc = $instCreate; exe = $instExe }) }
    $script:InstallerStarted = $true
    $saved = Save-State -Status 'installer_started' -InstallerPid $proc.Id -InstallerCreateUtc $instCreate -InstallerTree $tree -JobTracking $jobOk -Message 'installer started interactively with no arguments'
    if (-not $saved) { Write-Log 'handoff ownership changed after installer start; monitor exits without writing' }
    Write-Log ('installer started interactively; installer_pid={0}; arguments=<empty>' -f $proc.Id)
    $lastHeartbeat = [DateTime]::UtcNow
    $lastTree = [DateTime]::UtcNow
    $lastCim = [DateTime]::UtcNow
    $lastAlive = [DateTime]::UtcNow
    $settleMs = 1600
    while ($true) {
        if (-not (Test-Ownership)) { Write-Log 'handoff ownership changed; monitor stops'; break }
        $rootExited = $false
        try { $rootExited = [bool]$proc.HasExited } catch { $rootExited = $true }
        if (([DateTime]::UtcNow - $lastCim).TotalMilliseconds -gt 400) {
            Update-TrackedFromCim -Tracked $tracked
            $lastCim = [DateTime]::UtcNow
        }
        $jobActive = 0
        if ($jobOk) {
            try { $jobActive = [ArrayReaderJob]::Active($job) } catch { $jobActive = -1 }
            if ($jobActive -lt 0) {
                Write-Log 'job accounting query failed; keeping parent-pid tracking'
                $jobOk = $false
            } else {
                try {
                    foreach ($id in [ArrayReaderJob]::Pids($job)) { Add-TrackedPid -Tracked $tracked -ProcessId ([int]$id) }
                } catch { }
            }
        }
        if (-not $jobOk) { $jobActive = 0 }
        $alivePids = @()
        foreach ($key in @($tracked.Keys)) {
            try {
                $gp = [System.Diagnostics.Process]::GetProcessById([int]$key)
                if (-not $gp.HasExited) { $alivePids += [int]$key }
            } catch { }
        }
        if ($alivePids.Count -gt 0 -or $jobActive -gt 0) { $lastAlive = [DateTime]::UtcNow }
        if ($rootExited -and $jobActive -le 0 -and $alivePids.Count -eq 0) {
            # ZH: 根进程与已追踪子进程均退出后，再等待一个短暂结算窗并持续扫描晚生子进程；只在窗口内确无存活进程才写终态。 EN: After root and tracked children exit, keep scanning for late children during a short settle window; write terminal state only when no tracked process is alive for the whole window.
            if (([DateTime]::UtcNow - $lastAlive).TotalMilliseconds -gt $settleMs) { break }
        } elseif ($rootExited -and $jobActive -gt 0) {
            # ZH: Job 仍报告活动进程但当前未列出 PID，保守等待。 EN: Job still reports active processes without listed PIDs; wait conservatively.
            $lastAlive = [DateTime]::UtcNow
        }
        if (([DateTime]::UtcNow - $lastTree).TotalMilliseconds -gt 600) {
            try { $tree = @(Get-TrackedTree -Tracked $tracked) } catch { }
            $lastTree = [DateTime]::UtcNow
        }
        if (([DateTime]::UtcNow - $lastHeartbeat).TotalMilliseconds -gt 2000) {
            try { $null = Save-State -Status 'installer_started' -InstallerPid $proc.Id -InstallerCreateUtc $instCreate -InstallerTree $tree -JobTracking $jobOk -Message 'installer running' } catch { }
            $lastHeartbeat = [DateTime]::UtcNow
        }
        Start-Sleep -Milliseconds 200
    }
    Update-TrackedFromCim -Tracked $tracked
    try { $tree = @(Get-TrackedTree -Tracked $tracked) } catch { }
    # ZH: 终态同时记录 Job 追踪标志与最后的进程树；结果未知（不以退出推断成功）。 EN: Terminal state records job-tracking flag and the last process tree; outcome remains unverified (exit is not success).
    if ($tree.Count -eq 0) { $tree = @() }
    $finishedSaved = Save-State -Status 'installer_finished' -InstallerPid $proc.Id -InstallerCreateUtc $instCreate -InstallerTree $tree -JobTracking $jobOk -Message 'installer process tree exited; installation outcome not verified'
    if ($finishedSaved) {
        Write-Log ('installer process tree exited; installer_pid={0}; outcome=<not verified>' -f $proc.Id)
    }
    exit 0
} catch {
    $message = $_.Exception.Message
    if ($script:InstallerStarted -and $null -ne $proc) {
        Write-Log ('monitor_failed: ' + $message)
        try { $null = Save-State -Status 'installer_monitor_failed' -InstallerPid $proc.Id -Message $message -Code 'monitor_failed' } catch { }
        exit 4
    }
    if (Test-Cancelled) {
        Write-Log ('handoff cancelled while handling failure; installer not started: ' + $message)
        $null = Write-CancelAck 'cancelled_during_failure'
        exit 0
    }
    Fail 'launcher_failed' $message
    exit 1
} finally {
    if ($job -ne [IntPtr]::Zero) { try { [ArrayReaderJob]::Close($job) } catch { } }
    if ($null -ne $script:Mutex) { try { $script:Mutex.Dispose() } catch { } }
}
"""

_LAUNCH_LOCK = threading.RLock()


def _handoff_root(cache_dir=None, state_dir=None) -> Path:
    # ZH: 启动器文件默认放在用户数据目录的 software_update_handoff；若传入的 cache_dir 名为 software_downloads 则取其父目录，便于隔离测试。
    # EN: Launcher files default to software_update_handoff under the app data directory; a cache_dir named software_downloads maps to its parent, keeping tests isolated.
    if state_dir is not None and str(state_dir) != "":
        return Path(os.path.abspath(os.fspath(state_dir))).resolve()
    if cache_dir is not None and str(cache_dir) != "":
        c = Path(os.path.abspath(os.fspath(cache_dir))).resolve()
        if c.name.casefold() == "software_downloads":
            return c.parent / H.HANDOFF_DIR_NAME
        return c / H.HANDOFF_DIR_NAME
    return H.default_handoff_root()


def handoff_paths(cache_dir=None, state_dir=None) -> dict:
    "ZH: 返回固定脚本/参数/状态/锁/日志与 close 协议文件的路径（不创建文件）。 EN: Return paths for the fixed script/args/state/lock/log and close-protocol files without creating anything."
    root = _handoff_root(cache_dir, state_dir)
    return {
        "root": root,
        "script": root / SCRIPT_NAME,
        "config": root / CONFIG_NAME,
        "state": root / STATE_NAME,
        "lock": root / LOCK_NAME,
        "log": root / LOG_NAME,
        "close_request": H.close_request_path(),
        "close_ack": H.close_ack_path(),
    }


def _safe_token(token):
    "ZH: 仅接受十六进制 launch_token，避免取消信号路径被任意拼接。 EN: Accept only hex launch_token values so cancellation signal paths cannot be traversed."
    s = str(token or "")
    if 8 <= len(s) <= 64 and all(c in "0123456789abcdefABCDEF" for c in s):
        return s
    return ""


def _cancel_signal_path(paths, token):
    t = _safe_token(token)
    if t and isinstance(paths, dict) and paths.get("root") is not None:
        return Path(paths["root"]) / (CANCEL_SIGNAL_PREFIX + t + ".json")
    return None


def _cancel_ack_path(paths, token):
    t = _safe_token(token)
    if t and isinstance(paths, dict) and paths.get("root") is not None:
        return Path(paths["root"]) / (CANCEL_ACK_PREFIX + t + ".json")
    return None


def _cancel_marker_present(paths, token):
    "ZH: 是否存在本代取消信号文件（存在即视为撤回意图，不依赖其中文本；损坏/不可读同样按已撤回保护）。 EN: Whether this generation's cancellation signal file exists (existence means withdrawal intent, never relying on the JSON text; corrupt/unreadable still protects as withdrawn)."
    p = _cancel_signal_path(paths, token)
    if p is None:
        return False
    try:
        return p.exists()
    except Exception:
        return False


def _utc_now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _append_log(path, message: str):
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        line = "[%s] %s\n" % (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", message)
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(line)
    except Exception:
        pass


def _atomic_write_text(path, text: str, encoding: str = "utf-8", *, attempts: int = 80, delay: float = 0.025):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp-" + os.urandom(4).hex())
    try:
        # ZH: 固定脚本/JSON 以原样换行写入（newline=""），避免 Windows 文本模式把 \n 改成 \r\n 导致模板漂移。
        # EN: Write the fixed script/JSON with verbatim newlines (newline="") so Windows text mode never rewrites \n to \r\n and changes the template.
        with open(tmp, "w", encoding=encoding, newline="") as f:
            f.write(text)
            f.flush()
        # ZH: 并发等待方会持续读取 lock/state；Windows 上目标被短暂打开时 os.replace 可报 sharing violation（WinError 5/32/33）。在所有权不变的前提下做有界重试，避免“已 spawned 但锁阶段/launcher_pid 更新丢失”或瞬时写失败被误当持久故障。 EN: Concurrent waiters keep reading lock/state; on Windows os.replace can fail transiently with a sharing violation (WinError 5/32/33) while the target is briefly open. Retry boundedly without changing ownership so a post-spawn lock stage/PID update is not lost or a transient write failure is mistaken for a persistent one.
        attempts = max(1, int(attempts))
        for attempt in range(attempts):
            try:
                os.replace(tmp, p)
                break
            except OSError as exc:
                transient = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)
                if not transient or attempt + 1 >= attempts:
                    raise
                time.sleep(max(0.0, float(delay)))
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_write_json(path, doc, *, attempts: int = 80, delay: float = 0.025):
    _atomic_write_text(path, json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=False) + "\n", encoding="utf-8",
                       attempts=attempts, delay=delay)


def _quick_write_json(path, doc, *, attempts: int = 3, delay: float = 0.015):
    """ZH: 非阻塞取消路径的短有界写入；失败立即返回 False，由调用方保持保护并异步重试，不在 UI 线程做约 2 秒重试循环。 EN: Short bounded write for the non-blocking cancellation path; returns False quickly on failure so the caller keeps protection and retries asynchronously instead of running a ~2s retry loop on the UI thread."""
    try:
        _atomic_write_json(path, doc, attempts=attempts, delay=delay)
        return True
    except Exception:
        return False


def read_handoff_state(cache_dir=None, state_dir=None):
    "ZH: 读取启动器状态文件；不存在/损坏返回 None。 EN: Read the launcher state file; missing/corrupt returns None."
    p = handoff_paths(cache_dir, state_dir)["state"]
    return H._read_json(p)


def reset_handoff_state(cache_dir=None, state_dir=None) -> dict:
    "ZH: 仅用于测试/故障恢复：删除锁、状态与参数文件（保留日志与脚本），返回删除项；正常路径不需要调用。 EN: Test/failure-recovery only: remove the lock, state and args files (keep log/script) and return what was removed; normal flow never needs it."
    paths = handoff_paths(cache_dir, state_dir)
    removed = []
    for key in ("lock", "state", "config"):
        try:
            if paths[key].exists():
                paths[key].unlink()
                removed.append(key)
        except OSError:
            pass
    return {"ok": True, "removed": removed, "paths": {k: str(v) for k, v in paths.items()}}


def _pid_alive(pid) -> bool:
    # ZH: 只读探测进程是否仍存活；绝不结束进程。Windows 用 OpenProcess/GetExitCodeProcess，不调用 os.kill。
    # EN: Read-only liveness probe; never terminates anything. Windows uses OpenProcess/GetExitCodeProcess and never os.kill.
    if type(pid) is not int or pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.restype = ctypes.c_void_p
            handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                err = ctypes.get_last_error()
                # 5 = access denied: conservative, assume alive; other errors (87 etc.) mean gone. | ZH: 5=拒绝访问，保守视为仍存活；其他错误（87 等）表示进程已退出。
                return err == 5
            try:
                code = ctypes.c_ulong(0)
                if k32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
                    return code.value == STILL_ACTIVE
                return True
            finally:
                k32.CloseHandle(ctypes.c_void_p(handle))
        except Exception:
            return True
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _process_create_time_utc(pid):
    # ZH: 读取原进程创建时间，供 PowerShell 识别 PID 复用；失败返回空串（脚本仍用进程句柄 WaitForExit）。
    # EN: Read the original process creation time so PowerShell can detect PID reuse; return an empty string on failure (the script still uses the process handle WaitForExit).
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ""
        try:
            creation = wintypes.FILETIME()
            exit_time = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if not k32.GetProcessTimes(ctypes.c_void_p(handle), ctypes.byref(creation), ctypes.byref(exit_time),
                                       ctypes.byref(kernel), ctypes.byref(user)):
                return ""
            ticks = (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
            dt = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)
            return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        finally:
            k32.CloseHandle(ctypes.c_void_p(handle))
    except Exception:
        return ""


def _ps_exe() -> str:
    if sys.platform == "win32":
        root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\\Windows"
        candidate = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"


def _default_spawn(argv, *, cwd=None):
    # ZH: 使用 argv 列表直接启动 PowerShell，绝不经过 shell；隐藏控制台但保留安装器/错误弹窗的交互能力。
    # EN: Start PowerShell directly from an argv list, never through a shell; hide the console while keeping the installer/error dialogs interactive.
    kwargs = {"cwd": str(cwd) if cwd else None, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
              "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(list(argv), **kwargs)


def _proc_pid(proc):
    if type(proc) is int:
        return proc
    pid = getattr(proc, "pid", None)
    return pid if type(pid) is int and pid > 0 else None


def _proc_poll(proc):
    if proc is None or not hasattr(proc, "poll"):
        return None
    try:
        return proc.poll()
    except Exception:
        return None


def _show_error_message(title: str, message: str):
    "ZH: 原生可见错误提示（Python 侧启动失败时使用）。 EN: Native visible error prompt used for Python-side launch failures."
    if sys.platform != "win32":
        return
    try:
        import ctypes
        MB_OK = 0
        MB_ICONERROR = 0x10
        MB_SETFOREGROUND = 0x10000
        MB_TOPMOST = 0x40000
        ctypes.windll.user32.MessageBoxW(0, str(message), str(title), MB_OK | MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST)
    except Exception:
        pass


def _user_failure_message(message: str, plan: dict, log_path) -> str:
    return ("ArrayReader 更新未能继续，安装器未启动。\n%s\n请关闭 ArrayReader 后手动运行已核验的安装器：\n%s\n日志：%s\n\n"
            "ArrayReader update could not continue; the installer was not started.\n%s\nClose ArrayReader and run the verified installer manually:\n%s\nLog: %s") % (
                message, plan.get("installer_path", ""), log_path, message, plan.get("installer_path", ""), log_path)


def _notify_failure(notify_fn, plan: dict, log_path, message: str):
    if notify_fn is None:
        return
    try:
        notify_fn(_tr_title(), _user_failure_message(message, plan, log_path))
    except Exception:
        pass


def _tr_title() -> str:
    return "ArrayReader 更新 / Update"


def _failure_error(message: str, code: str, paths, plan: dict, log_path, notify_fn) -> H.HandoffError:
    # ZH: 失败路径绝不按路径直接删锁：锁/状态可能已属于新任务；保留 failed 记录由下一次受互斥保护的检查核验并归档。 EN: Failure paths never unlink the lock by path: it may now belong to a newer task; keep the failed record for the next guarded inspection to verify and archive.
    _append_log(log_path, "launcher failure: " + str(message))
    _notify_failure(notify_fn, plan, log_path, str(message))
    err = H.HandoffError("update launcher failed: " + str(message), code or "launcher_failed", detail=str(log_path))
    err.log_path = str(log_path)
    err.recovery_path = str(plan.get("installer_path", ""))
    err.state_path = str(paths["state"])
    return err


def _as_utc_epoch(value):
    """ZH: 解析记录中的 ISO 时间或时间戳为 UTC 秒；失败返回 None。 EN: Parse an ISO timestamp or numeric epoch from a record into UTC seconds; None on failure."""
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except Exception:
            return None
    dt = H._parse_utc(value)
    return dt.timestamp() if dt is not None else None


def _file_mtime(path):
    try:
        return float(Path(path).stat().st_mtime)
    except OSError:
        return None


def _record_epoch(state, lock, paths):
    """ZH: 取本轮记录时间：优先状态/锁的 updated_utc/created_utc，其次文件 mtime；不把“文件年龄”当作解锁条件。 EN: Record timestamp from state/lock fields, falling back to file mtimes; file age is never used as an unlock timeout."""
    vals = []
    for doc in (state, lock):
        if isinstance(doc, dict):
            for key in ("updated_utc", "created_utc", "heartbeat_utc", "started_utc"):
                v = _as_utc_epoch(doc.get(key))
                if v is not None:
                    vals.append(v)
    if vals:
        return max(vals)
    for key in ("state", "lock"):
        v = _file_mtime(paths[key])
        if v is not None:
            vals.append(v)
    return max(vals) if vals else None


def _norm_path(value):
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(value))))
    except Exception:
        return ""


def _same_path(a, b):
    na, nb = _norm_path(a), _norm_path(b)
    return bool(na and nb and na == nb)


def _path_within(path, root):
    """ZH: 严格检查文件位于交接根目录内（用于拒绝清理其他目录/便携实例的文件）。 EN: Strictly check a file lives under the handoff root so files from other directories/portable instances are never cleaned."""
    np, nr = _norm_path(path), _norm_path(root)
    if not np or not nr:
        return False
    return np == nr or np.startswith(nr + os.sep)


def _read_json_once(path):
    "ZH: 单次读取记录；区分缺失/损坏/无权限/软链接。 EN: Single read of a record distinguishing missing/corrupt/unreadable/symlink."
    p = Path(path)
    try:
        if not p.exists():
            return ("missing", None, "")
        if p.is_symlink():
            return ("unsafe", None, "record path is a symbolic link")
        raw = p.read_text(encoding="utf-8-sig")
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            return ("corrupt", None, "record JSON is not an object")
        return ("ok", obj, "")
    except FileNotFoundError:
        return ("missing", None, "")
    except PermissionError as exc:
        return ("unreadable", None, str(exc))
    except Exception as exc:
        return ("corrupt", None, type(exc).__name__ + ": " + str(exc))


def _inspect_read_json(path, *, attempts: int = 4, delay: float = 0.01):
    """ZH: 区分不存在/损坏/无权限/软链接；对并发原子替换期间的短暂共享冲突/半成品做有界重试，持久损坏仍在重试后返回 uncertain。 EN: Distinguish missing/corrupt/unreadable/symlink; bounded retries absorb transient sharing conflicts during concurrent atomic replacement, while persistent corruption is still reported after the retries."""
    res = _read_json_once(path)
    if res[0] in ("ok", "missing", "unsafe"):
        return res
    for _ in range(max(0, int(attempts) - 1)):
        time.sleep(delay)
        res = _read_json_once(path)
        if res[0] in ("ok", "missing", "unsafe"):
            return res
    return res


def _read_json_stable(path, *, attempts: int = 5, delay: float = 0.01):
    "ZH: 供启动器关键路径读取 docs；只对已存在文件的短暂解析/共享失败重试，缺失或持续损坏返回 None。 EN: Stable read for launcher critical paths; retries transient parse/share failures only for existing files; missing or persistently corrupt returns None."
    p = Path(path)
    for i in range(max(1, int(attempts))):
        if not p.exists():
            return None
        doc = H._read_json(p)
        if doc is not None:
            return doc
        if i + 1 < attempts:
            time.sleep(delay)
    return None


def _win_process_details(pid):
    """ZH: 只读查询进程创建时间与映像路径；返回 access=ok/denied/dead/unknown。 EN: Read-only process creation time and image path; access is ok/denied/dead/unknown."""
    out = {"access": "unknown", "create_time_utc": "", "exe": ""}
    if sys.platform != "win32":
        if _pid_alive(pid):
            out["access"] = "unknown"
        else:
            out["access"] = "dead"
        return out
    try:
        import ctypes
        from ctypes import wintypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            err = ctypes.get_last_error()
            out["access"] = "denied" if err == 5 else ("dead" if err in (87, 1168) else "unknown")
            return out
        try:
            code = wintypes.DWORD(0)
            if k32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)) and code.value != STILL_ACTIVE:
                out["access"] = "dead"
                return out
            creation = wintypes.FILETIME()
            exit_time = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if k32.GetProcessTimes(ctypes.c_void_p(handle), ctypes.byref(creation), ctypes.byref(exit_time),
                                   ctypes.byref(kernel), ctypes.byref(user)):
                ticks = (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
                dt = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)
                out["create_time_utc"] = dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buf))
            fn = getattr(k32, "QueryFullProcessImageNameW", None)
            if fn is not None:
                fn.restype = wintypes.BOOL
                fn.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)]
                if fn(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size)):
                    out["exe"] = buf.value
            out["access"] = "ok" if (out["create_time_utc"] or out["exe"]) else "unknown"
            return out
        finally:
            k32.CloseHandle(ctypes.c_void_p(handle))
    except Exception:
        return {"access": "unknown", "create_time_utc": "", "exe": ""}


def _probe_process(pid):
    """ZH: 统一进程探测；遵循 _pid_alive（测试可替换）并补充创建时间/映像，权限不足或信息不全不猜测。 EN: Unified process probe; honours _pid_alive (test seam) and adds creation time/image; incomplete or denied data is never guessed."""
    result = {"pid": pid, "alive": False, "access": "dead", "create_time_utc": "", "exe": ""}
    if type(pid) is not int or pid <= 0:
        return result
    try:
        alive = bool(_pid_alive(pid))
    except Exception:
        result["alive"] = True
        result["access"] = "unknown"
        return result
    if not alive:
        return result
    details = _win_process_details(pid)
    result["alive"] = True
    result["create_time_utc"] = str(details.get("create_time_utc") or "")
    result["exe"] = str(details.get("exe") or "")
    access = str(details.get("access") or "unknown")
    if access == "dead":
        # ZH: 替身 _pid_alive 返回 True 但真实查询已退出：按“信息不足”保守处理。 EN: A test seam says alive while the real query says exited: stay conservative as unknown.
        access = "unknown"
    result["access"] = access
    return result


def _process_table():
    """ZH: 读取只读进程表（PID/父 PID/映像名）用于安装器后代；快照不可用返回 None。 EN: Read-only process table (PID/parent/image name) for installer descendants; None when the snapshot is unavailable."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE_VALUE:
            return None
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            rows = []
            ok = k32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(entry))
            while ok:
                rows.append({"pid": int(entry.th32ProcessID), "ppid": int(entry.th32ParentProcessID),
                             "exe_name": str(entry.szExeFile or "")})
                ok = k32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(entry))
            return rows
        finally:
            k32.CloseHandle(ctypes.c_void_p(snap))
    except Exception:
        return None


def _mutex_key(paths):
    root = _norm_path(paths["root"])
    return hashlib.sha256(root.encode("utf-8")).hexdigest()[:24]


def _handoff_mutex_name(paths):
    return "Local\\ArrayReader.UpdateHandoff." + _mutex_key(paths)


def _create_named_mutex(name):
    """ZH: 创建/打开命名互斥对象；返回 (handle, created, error, denied)。对象在任意句柄存活期间一直存在，用于跨线程/跨进程原子互斥与安装期持续保护。 EN: Create/open a named mutex object; returns (handle, created, error, denied). The object lives while any handle exists and provides atomic cross-thread/cross-process exclusion and continuous protection during installation."""
    if sys.platform != "win32":
        return (None, False, 0, False)
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        ctypes.set_last_error(0)
        handle = k32.CreateMutexW(None, 0, str(name))
        err = ctypes.get_last_error()
        if not handle:
            return (None, False, int(err), int(err) == 5)
        return (int(handle), int(err) != 183, int(err), False)
    except Exception:
        return (None, False, 0, False)


def _close_named_mutex(handle):
    if not handle or sys.platform != "win32":
        return
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CloseHandle(ctypes.c_void_p(int(handle)))
    except Exception:
        pass


def _named_mutex_held(name):
    """ZH: 检查命名互斥是否存在；True=仍被持有，False=不存在，None=无法判断。仅查询不创建、不抢占。 EN: Check whether a named mutex object exists; True=held, False=absent, None=unknown. Read-only, never creates or preempts."""
    if not name or sys.platform != "win32":
        return False
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenMutexW.restype = ctypes.c_void_p
        k32.OpenMutexW.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_wchar_p]
        handle = k32.OpenMutexW(0x00100000, 0, str(name))
        if handle:
            k32.CloseHandle(ctypes.c_void_p(handle))
            return True
        err = ctypes.get_last_error()
        if err == 5:
            return None
        return False
    except Exception:
        return None


def _exe_base(path):
    try:
        return os.path.basename(str(path or "")).casefold()
    except Exception:
        return ""


def _assess_process(pid, *, role, create_rec="", exe_rec="", installer_path="", record_epoch=None, legacy=False):
    """ZH: 核对进程归属：构建时间+映像路径+旧记录启动窗口共同判定，PID 复用/已退出/无权限/信息缺失分别返回。 EN: Verify process ownership using creation time, image path and legacy start window; returns owned/reused/dead/unknown separately."""
    ev = {"role": role, "pid": pid, "alive": False, "create_time_utc": "", "exe": "",
          "access": "unknown", "verdict": "unknown", "reason": ""}
    probe = _probe_process(pid)
    ev.update({"alive": bool(probe.get("alive")), "create_time_utc": probe.get("create_time_utc", ""),
               "exe": probe.get("exe", ""), "access": probe.get("access", "unknown")})
    if not ev["alive"]:
        ev["verdict"] = "dead"
        return ev
    if ev["access"] == "denied":
        ev["reason"] = "access_denied"
        return ev
    actual_create = str(ev.get("create_time_utc") or "")
    actual_exe = str(ev.get("exe") or "")
    if create_rec:
        if not actual_create:
            ev["reason"] = "create_time_unavailable"
            return ev
        try:
            delta = abs((H._parse_utc(actual_create) - H._parse_utc(create_rec)).total_seconds())
        except Exception:
            delta = 999999.0
        if delta > 2.5:
            ev["verdict"] = "reused"
            ev["reason"] = "create_time_mismatch"
            return ev
    expected_exe = str(exe_rec or "")
    if role in ("launcher", "monitor") and not expected_exe:
        if actual_exe:
            if _exe_base(actual_exe) not in ("powershell.exe", "pwsh.exe"):
                ev["verdict"] = "reused"
                ev["reason"] = "not_launcher_image"
                return ev
        else:
            ev["reason"] = "image_unavailable"
            return ev
    elif role == "installer":
        expected_exe = expected_exe or str(installer_path or "")
        if expected_exe:
            if not actual_exe:
                ev["reason"] = "image_unavailable"
                return ev
            if not _same_path(actual_exe, expected_exe):
                ev["verdict"] = "reused"
                ev["reason"] = "installer_image_mismatch"
                return ev
    elif expected_exe:
        if actual_exe and not _same_path(actual_exe, expected_exe):
            ev["verdict"] = "reused"
            ev["reason"] = "image_mismatch"
            return ev
        if not actual_exe:
            ev["reason"] = "image_unavailable"
            return ev
    if legacy and not create_rec:
        if not actual_create:
            ev["reason"] = "legacy_create_time_unavailable"
            return ev
        start = _as_utc_epoch(actual_create)
        if start is None or record_epoch is None:
            ev["reason"] = "legacy_start_time_unverifiable"
            return ev
        if role in ("launcher", "monitor"):
            if start > record_epoch + 30.0 or start < record_epoch - 900.0:
                ev["verdict"] = "reused"
                ev["reason"] = "legacy_start_window_mismatch"
                return ev
        else:
            if start > record_epoch + 60.0:
                ev["verdict"] = "reused"
                ev["reason"] = "legacy_start_window_mismatch"
                return ev
    ev["verdict"] = "owned"
    return ev


def _tree_entries(doc):
    raw = doc.get("installer_tree") if isinstance(doc, dict) else None
    out = []
    if isinstance(raw, list):
        for item in raw[:64]:
            if isinstance(item, dict):
                pid = item.get("pid")
                if type(pid) is int and pid > 0:
                    out.append({"pid": pid, "create_time_utc": str(item.get("create_time_utc") or ""),
                                "exe": str(item.get("exe") or "")})
    return out


def _is_temp_path(path):
    low = _norm_path(path)
    if not low:
        return False
    for key in ("TEMP", "TMP"):
        base = _norm_path(os.environ.get(key, ""))
        if base and (low == base or low.startswith(base + os.sep)):
            return True
    if os.name == "nt":
        base = _norm_path(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Temp"))
        if base and (low == base or low.startswith(base + os.sep)):
            return True
    return False


def _candidate_installer_child(entry, installer_path, record_epoch, timeout):
    """ZH: 旧记录/崩溃监视器下，识别已失去父进程记录但仍可能属于本轮的安装器子进程；只按父 PID+创建窗口+安装器/临时目录特征作为“不确定保护”，不据此判定成功或强杀。 EN: Identify possible installer children whose parent record is gone; parent PID+creation window+installer/temp traits only produce uncertain protection, never success or termination."""
    base = _exe_base(installer_path)
    cbase = _exe_base(entry.get("exe") or entry.get("exe_name") or "")
    if base and cbase and cbase == base:
        return True
    if cbase in ("setup.tmp", "setup.exe", "isetup.exe", "_isetup.exe"):
        if _is_temp_path(entry.get("exe") or "") or _is_temp_path(entry.get("exe_name") or ""):
            return True
    if base and cbase and ("setup" in cbase) and ("arrayreader" in cbase):
        return True
    return False


def _inspection_base():
    return {
        "schema": 1,
        "state": "empty",
        "active": False,
        "reclaimable": False,
        "duplicate_eligible": False,
        "code": "",
        "detail": "",
        "identity": "",
        "same_plan": False,
        "foreign": False,
        "existing": {},
        "evidence": {"processes": [], "mutex": None, "record_epoch": None, "record_age_seconds": None},
    }


def _make_uncertain(base, code, detail, **extra):
    base["state"] = "uncertain"
    base["active"] = True
    base["reclaimable"] = False
    base["code"] = code
    base["detail"] = detail
    base.update(extra)
    return base


def _make_ended(base, code, detail, **extra):
    base["state"] = "ended"
    base["active"] = False
    base["reclaimable"] = True
    base["code"] = code
    base["detail"] = detail
    base.update(extra)
    return base


def _initial_state(plan: dict, pid: int, log_path, launcher_pid=None, *, launch_token="", mutex_name="",
                     app_dir="", target_app_dir="", handoff_root="") -> dict:
    return {
        "schema": LAUNCHER_SCHEMA,
        "kind": LAUNCHER_STATE_KIND,
        "identity": plan["identity"],
        "installer_path": plan["installer_path"],
        "filename": plan["filename"],
        "version": plan.get("version", ""),
        "current_version": plan.get("current_version", ""),
        "channel": plan.get("channel", ""),
        "source": plan.get("source", ""),
        "asset_sha256": plan.get("asset_sha256", ""),
        "bytes": plan.get("bytes", 0),
        "cache_dir": plan.get("cache_dir", ""),
        "original_pid": pid,
        "launcher_pid": launcher_pid,
        "monitor_pid": launcher_pid,
        "installer_pid": None,
        "installer_tree": [],
        "status": "starting",
        "code": "",
        "message": "launcher spawn pending",
        "log_path": str(log_path),
        "recovery_path": plan.get("installer_path", ""),
        "app_dir": app_dir,
        "target_app_dir": target_app_dir,
        "handoff_root": handoff_root,
        "launch_token": launch_token,
        "mutex_name": mutex_name,
        "updated_utc": _utc_now_text(),
    }


def _record_paths_match(doc, paths):
    """ZH: 锁/状态记录只允许引用本轮交接根目录中的固定文件；它处路径不得被清理。 EN: Lock/state records may only reference fixed files in this handoff root; paths elsewhere are never cleaned."""
    if not isinstance(doc, dict):
        return False, "record is not an object"
    checks = (("state_path", "state"), ("config_path", "config"), ("script_path", "script"), ("lock_path", "lock"))
    for key, name in checks:
        val = doc.get(key)
        if val not in (None, ""):
            if not _path_within(val, paths["root"]):
                return False, key + " is outside the handoff root"
            if not _same_path(val, paths[name]):
                return False, key + " does not match this handoff root"
    hr = doc.get("handoff_root")
    if hr not in (None, ""):
        if not _same_path(hr, paths["root"]):
            return False, "handoff_root does not match"
    return True, ""


def _existing_summary(state, lock):
    src = state if isinstance(state, dict) and state else (lock if isinstance(lock, dict) else {})
    keys = ("schema", "identity", "status", "code", "message", "version", "current_version", "installer_path",
            "filename", "original_pid", "launcher_pid", "monitor_pid", "installer_pid", "updated_utc",
            "created_utc", "heartbeat_utc", "log_path", "recovery_path", "app_dir", "target_app_dir",
            "launch_token", "mutex_name", "job_tracking")
    out = {}
    for key in keys:
        if key in src and src.get(key) not in (None, ""):
            out[key] = src.get(key)
    return out


def _inspect_handoff_impl(paths, *, timeout=45.0, plan=None, app_dir=None, now=None, mutex_probe=None):
    """ZH: 只读判断交接记录的真实状态，区分 active/ended/uncertain/foreign；不使用固定超时解锁，不删除任何文件。 EN: Read-only classification of a handoff record into active/ended/uncertain/foreign; never unlocks by a fixed timeout and never deletes files."""
    base = _inspection_base()
    base["paths"] = {k: str(paths[k]) for k in ("root", "script", "config", "state", "lock", "log")}
    lock_status, lock, lock_err = _inspect_read_json(paths["lock"])
    state_status, state, state_err = _inspect_read_json(paths["state"])
    if lock_status == "missing" and state_status == "missing":
        base["code"] = "empty"
        return base
    bad = {"corrupt", "unreadable", "unsafe"}
    if lock_status in bad or state_status in bad:
        err = lock_err if lock_status in bad else state_err
        which = "lock" if lock_status in bad else "state"
        code = "handoff_record_unreadable" if (lock_status == "unreadable" or state_status == "unreadable") else "handoff_state_corrupt"
        return _make_uncertain(base, code, "handoff " + which + " record is unusable: " + (err or lock_status or state_status),
                               corrupt_field=which)
    if state_status == "missing":
        return _make_uncertain(base, "handoff_state_missing", "handoff lock exists but the state record is missing; ownership/installer progress cannot be established safely")
    # A state-only record (lock removed externally or after terminal cleanup) is still evaluated on its process evidence.
    schema_seen = set()
    for label, doc in (("lock", lock), ("state", state)):
        if not isinstance(doc, dict):
            continue
        schema = doc.get("schema")
        if schema not in (LAUNCHER_SCHEMA_LEGACY, LAUNCHER_SCHEMA):
            return _make_uncertain(base, "handoff_state_corrupt", "unsupported %s schema: %r" % (label, schema), corrupt_field=label)
        schema_seen.add(int(schema))
        expected_kind = LAUNCHER_LOCK_KIND if label == "lock" else LAUNCHER_STATE_KIND
        kind = doc.get("kind")
        if kind not in (None, expected_kind):
            return _make_uncertain(base, "handoff_state_corrupt", "%s kind mismatch: %r" % (label, kind), corrupt_field=label)
        identity = doc.get("identity")
        if not isinstance(identity, str) or not identity.strip():
            return _make_uncertain(base, "handoff_state_corrupt", "%s identity is missing" % label, corrupt_field=label)
        ok, why = _record_paths_match(doc, paths)
        if not ok:
            base["state"] = "foreign"
            base["active"] = True
            base["foreign"] = True
            base["code"] = "handoff_foreign_paths"
            base["detail"] = "existing handoff record does not belong to this handoff root: " + why
            return base
    state = state if isinstance(state, dict) else {}
    lock = lock if isinstance(lock, dict) else {}
    state_ident = str(state.get("identity") or "").strip()
    lock_ident = str(lock.get("identity") or "").strip()
    if state_ident and lock_ident and state_ident != lock_ident:
        return _make_uncertain(base, "handoff_state_corrupt", "lock and state identities differ; refusing to clean or overwrite")
    identity = state_ident or lock_ident
    base["identity"] = identity
    plan_ident = str(plan.get("identity") or "") if isinstance(plan, dict) else ""
    base["same_plan"] = bool(plan_ident and identity == plan_ident)
    base["existing"] = _existing_summary(state, lock)
    installer_path = str(state.get("installer_path") or "")
    if not installer_path or not os.path.isabs(installer_path) or not installer_path.lower().endswith(".exe"):
        return _make_uncertain(base, "handoff_state_corrupt", "state installer_path is not an absolute .exe path", corrupt_field="installer_path")
    current_app = H.normalize_app_dir(app_dir if app_dir is not None else H.default_target_app_dir())
    for label, doc in (("lock", lock), ("state", state)):
        for key in ("app_dir", "target_app_dir"):
            val = doc.get(key)
            if val not in (None, "") and current_app:
                if not H.dirs_equal(val, current_app):
                    base["state"] = "foreign"
                    base["active"] = True
                    base["foreign"] = True
                    base["code"] = "handoff_foreign_instance"
                    base["detail"] = "existing handoff belongs to another application instance/directory (%s=%s); this instance will not clean it" % (key, val)
                    return base
    record_epoch = _record_epoch(state, lock, paths)
    now_epoch = float(now) if isinstance(now, (int, float)) else time.time()
    age = (now_epoch - record_epoch) if record_epoch is not None else None
    base["evidence"]["record_epoch"] = record_epoch
    base["evidence"]["record_age_seconds"] = round(age, 3) if age is not None else None
    status = str(state.get("status") or "").strip().lower()
    schema = max(schema_seen) if schema_seen else LAUNCHER_SCHEMA_LEGACY
    legacy = schema < LAUNCHER_SCHEMA
    base["existing_schema"] = schema
    process_evidence = []
    base["evidence"]["processes"] = process_evidence
    mutex_name = str(state.get("mutex_name") or lock.get("mutex_name") or "")
    has_mutex = bool(mutex_name)
    mutex_state = False
    if has_mutex:
        try:
            mutex_state = mutex_probe(mutex_name) if mutex_probe is not None else _named_mutex_held(mutex_name)
        except Exception:
            mutex_state = None
        if mutex_state not in (True, False, None):
            mutex_state = None
    base["evidence"]["mutex"] = {"name": mutex_name, "held": mutex_state} if has_mutex else None

    launcher_pid = state.get("launcher_pid") if type(state.get("launcher_pid")) is int else lock.get("launcher_pid")
    launcher_create = str(state.get("launcher_create_time_utc") or lock.get("launcher_create_time_utc") or "")
    launcher_exe = str(state.get("launcher_exe") or lock.get("launcher_exe") or "")
    monitor_pid = state.get("monitor_pid") if type(state.get("monitor_pid")) is int else None
    installer_pid = state.get("installer_pid") if type(state.get("installer_pid")) is int else None
    installer_create = str(state.get("installer_create_time_utc") or "")
    installer_exe = str(state.get("installer_exe") or "")
    tree = _tree_entries(state)
    assessed = set()
    launcher_ev = None
    if type(launcher_pid) is int and launcher_pid > 0:
        launcher_ev = _assess_process(launcher_pid, role="launcher", create_rec=launcher_create, exe_rec=launcher_exe,
                                      record_epoch=record_epoch, legacy=legacy)
        process_evidence.append(launcher_ev)
        assessed.add(launcher_pid)
    if type(monitor_pid) is int and monitor_pid > 0 and monitor_pid != launcher_pid:
        process_evidence.append(_assess_process(monitor_pid, role="monitor", create_rec=str(state.get("monitor_create_time_utc") or ""),
                                                exe_rec=str(state.get("monitor_exe") or ""), record_epoch=record_epoch, legacy=legacy))
        assessed.add(monitor_pid)
    installer_ev = None
    if type(installer_pid) is int and installer_pid > 0:
        installer_ev = _assess_process(installer_pid, role="installer", create_rec=installer_create, exe_rec=installer_exe,
                                       installer_path=installer_path, record_epoch=record_epoch, legacy=legacy)
        process_evidence.append(installer_ev)
        assessed.add(installer_pid)
    for item in tree:
        if item["pid"] in assessed:
            continue
        process_evidence.append(_assess_process(item["pid"], role="descendant", create_rec=item["create_time_utc"],
                                                exe_rec=item["exe"], installer_path=installer_path,
                                                record_epoch=record_epoch, legacy=legacy))
        assessed.add(item["pid"])

    def _verdicts():
        return [e for e in process_evidence if e.get("verdict") in ("owned", "owned_child", "candidate", "unknown")]

    def _owned_installer_pids():
        out = set()
        for e in process_evidence:
            if e.get("verdict") == "owned" and e.get("role") in ("installer", "descendant"):
                out.add(e["pid"])
            if e.get("verdict") == "owned_child":
                out.add(e["pid"])
        return out

    deep_needed = not (has_mutex and mutex_state is True)
    table = None
    if deep_needed and (installer_pid or tree):
        table = _process_table()
        base["evidence"]["process_table_available"] = table is not None
    # Any process spawned by a still-live owned installer/descendant is part of the installer tree.
    if deep_needed and table is not None:
        roots = _owned_installer_pids()
        if roots:
            changed = True
            while changed:
                changed = False
                for row in table:
                    pid, ppid = row.get("pid"), row.get("ppid")
                    if pid in roots or pid in assessed or pid is None or ppid not in roots:
                        continue
                    probe = _probe_process(pid)
                    if not probe.get("alive"):
                        assessed.add(pid)
                        continue
                    ev = {"role": "owned_child", "pid": pid, "alive": True,
                          "create_time_utc": probe.get("create_time_utc", ""), "exe": probe.get("exe", ""),
                          "access": probe.get("access", "unknown"),
                          "verdict": "owned_child" if probe.get("access") != "denied" else "unknown",
                          "reason": "" if probe.get("access") != "denied" else "access_denied"}
                    process_evidence.append(ev)
                    assessed.add(pid)
                    if ev["verdict"] == "owned_child":
                        roots.add(pid)
                        changed = True
    # When the recorded parent has already exited, look for a just-created installer child that has no recorded tree entry.
    if deep_needed and table is not None and not _owned_installer_pids():
        parents = set()
        if installer_pid:
            parents.add(installer_pid)
        for item in tree:
            parents.add(item["pid"])
        for row in table:
            pid, ppid = row.get("pid"), row.get("ppid")
            if pid is None or pid in assessed or ppid not in parents:
                continue
            row_exe_name = str(row.get("exe_name") or "")
            probe = _probe_process(pid)
            if not probe.get("alive"):
                assessed.add(pid)
                continue
            exe_val = str(probe.get("exe") or "")
            joined = {"pid": pid, "ppid": ppid, "exe": exe_val, "exe_name": row_exe_name}
            creation = _as_utc_epoch(probe.get("create_time_utc"))
            window_ok = True
            if creation is not None and record_epoch is not None:
                upper = record_epoch + max(900.0, float(timeout) * 2.0 + 120.0)
                window_ok = (creation >= record_epoch - 120.0) and (creation <= upper)
            if not window_ok:
                continue
            if _candidate_installer_child(joined, installer_path, record_epoch, timeout) or (probe.get("access") == "denied" and creation is not None):
                ev = {"role": "candidate", "pid": pid, "alive": True,
                      "create_time_utc": probe.get("create_time_utc", ""), "exe": exe_val,
                      "access": probe.get("access", "unknown"), "verdict": "candidate",
                      "reason": "unrecorded installer descendant"}
                process_evidence.append(ev)
                assessed.add(pid)

    owned_active = [e for e in process_evidence if e.get("verdict") in ("owned", "owned_child")]
    unknown_active = [e for e in process_evidence if e.get("verdict") in ("unknown", "candidate")]
    table_needed = bool(installer_pid or tree)
    # Mutex presence is the authoritative continuous protection while the monitor is alive.
    if has_mutex and mutex_state is True:
        base["state"] = "active"
        base["active"] = True
        base["reclaimable"] = False
        base["duplicate_eligible"] = bool(base["same_plan"])
        base["code"] = "active_mutex"
        base["detail"] = "the handoff monitor still holds the named mutex (installer may be running or exiting)"
        return base
    if has_mutex and mutex_state is None:
        return _make_uncertain(base, "handoff_access_denied", "cannot determine whether the handoff mutex is still held (access denied)")
    if owned_active:
        roles = [e.get("role") for e in owned_active]
        code = "active_installer" if any(r in ("installer", "descendant", "owned_child") for r in roles) else "active_launcher"
        base["state"] = "active"
        base["active"] = True
        base["reclaimable"] = False
        base["duplicate_eligible"] = bool(base["same_plan"])
        base["code"] = code
        base["detail"] = "owned handoff process is still running: " + ", ".join(sorted({str(r) for r in roles})) + " pid(s) " + ", ".join(str(e["pid"]) for e in owned_active)
        return base
    if unknown_active:
        return _make_uncertain(base, "handoff_process_unknown", "a recorded handoff process or possible installer descendant cannot be classified safely; protection is kept")
    if table_needed and table is None and status in ("installer_started", "installer_monitor_failed", "starting", "waiting"):
        return _make_uncertain(base, "handoff_process_unknown", "process table is unavailable; cannot rule out an installer descendant")
    cancel_token = str(lock.get("cancel_token") or "")
    record_token = str(state.get("launch_token") or lock.get("launch_token") or "")
    signal_marked = bool((record_token and _cancel_marker_present(paths, record_token))
                         or (str(state.get("launch_token") or "") and _cancel_marker_present(paths, str(state.get("launch_token") or "")))
                         or (str(lock.get("launch_token") or "") and _cancel_marker_present(paths, str(lock.get("launch_token") or ""))))
    if (cancel_token and cancel_token == record_token or signal_marked) and not installer_pid and not tree:
        # ZH: 用户取消/窗口关闭后，即使旧脚本晚写了 waiting，只要所有权取消标记仍在且无安装器/存活启动器，就按已取消归档，避免后续重试被旧状态卡住。 EN: After user cancel/window close, even if an old script writes waiting late, a matching cancel marker with no installer/live monitor is classified ended-cancelled so retries are not blocked by stale state.
        return _make_ended(base, "ended_cancelled", "handoff was cancelled by its owner; stale launcher must not install")
    if status in ("starting", "waiting"):
        if installer_pid:
            return _make_uncertain(base, "handoff_unknown_status", "state is %s but records an installer pid without installer_started status" % status)
        if record_epoch is None:
            return _make_uncertain(base, "handoff_timestamp_missing", "cannot establish the startup grace window: record timestamp is missing")
        grace = max(ACTIVE_STATE_GRACE_SECONDS, float(timeout) + ACTIVE_STATE_GRACE_SECONDS)
        if age is not None and age < grace:
            base["state"] = "active"
            base["active"] = True
            base["reclaimable"] = False
            base["duplicate_eligible"] = bool(base["same_plan"])
            base["code"] = "active_starting_grace"
            base["detail"] = "handoff is within its startup grace window (%.1fs remaining)" % max(0.0, grace - age)
            return base
        return _make_ended(base, "ended_abandoned", "launcher never reported installer_started and no owned process remains after the startup grace window")
    if status in ("failed", "launcher_failed"):
        return _make_ended(base, "ended_failed", "previous handoff failed before any live installer process; state is retained for evidence and can be archived")
    if status in ("cancelled", "canceled"):
        return _make_ended(base, "ended_cancelled", "previous handoff was cancelled and no owned process remains")
    if status in ("installer_finished", "installer_exited", "completed"):
        return _make_ended(base, "ended_installer_finished", "installer monitor recorded that the installer process tree exited; installation outcome is not inferred from exit")
    if status == "installer_started":
        return _make_ended(base, "ended_installer_exited_after_start", "installer was started but no owned installer process or mutex remains; this does not prove installation success")
    if status == "installer_monitor_failed":
        return _make_ended(base, "ended_installer_monitor_lost", "installer monitor failed but no owned installer process remains; last recorded tree was verified empty, outcome is not inferred")
    return _make_uncertain(base, "handoff_unknown_status", "unrecognised handoff status: %r" % (status or "<missing>"))


def inspect_handoff(cache_dir=None, state_dir=None, *, timeout=45.0, plan=None, app_dir=None, now=None, mutex_probe=None):
    """ZH: 公开只读检测入口（供 UI “重新检测/查看详情”与测试使用）；返回可序列化分类与证据。 EN: Public read-only inspection entry for the UI Re-check/Details actions and tests; returns a serialisable classification and evidence."""
    try:
        t = float(timeout) if timeout is not None else 45.0
    except Exception:
        t = 45.0
    paths = handoff_paths(cache_dir, state_dir)
    try:
        return _inspect_handoff_impl(paths, timeout=t, plan=plan, app_dir=app_dir, now=now, mutex_probe=mutex_probe)
    except Exception as exc:
        base = _inspection_base()
        base["paths"] = {k: str(paths[k]) for k in ("root", "script", "config", "state", "lock", "log")}
        return _make_uncertain(base, "handoff_inspect_failed", "handoff inspection failed: " + type(exc).__name__ + ": " + str(exc))


def _archive_handoff(paths, inspection, *, now=None) -> dict:
    """ZH: 只归档已确认结束且所有权明确的本次交接记录（lock/state/config），保留日志副本；不删除根目录之外或外实例文件。 EN: Archive only a confirmed-ended, owned handoff record (lock/state/config) with a log snapshot; never remove files outside this root or belonging to another instance."""
    root = Path(paths["root"])
    existing = inspection.get("existing") if isinstance(inspection, dict) else {}
    identity = str((existing or {}).get("identity") or (inspection or {}).get("identity") or "unknown")
    token = str((existing or {}).get("launch_token") or "")
    safe_ident = "".join(c for c in identity if c.isalnum())[:12] or "unknown"
    safe_token = "".join(c for c in token if c.isalnum())[:8] or "legacy"
    now_epoch = float(now) if isinstance(now, (int, float)) else time.time()
    stamp = datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive_root = root / HANDOFF_ARCHIVE_DIR
    archive_dir = archive_root / (stamp + "-" + safe_ident + "-" + safe_token)
    suffix = 1
    while archive_dir.exists():
        suffix += 1
        archive_dir = archive_root / (stamp + "-" + safe_ident + "-" + safe_token + "-" + str(suffix))
    moved = []
    try:
        archive_dir.mkdir(parents=True, exist_ok=False)
        for key in ("lock", "state", "config"):
            src = Path(paths[key])
            if not src.exists():
                continue
            if src.is_symlink() or not _path_within(src, root):
                raise H.HandoffError("refusing to archive unsafe path: " + str(src), "handoff_archive_unsafe")
            dst = archive_dir / src.name
            os.replace(src, dst)
            moved.append(key)
        log_src = Path(paths["log"])
        if log_src.is_file() and _path_within(log_src, root):
            try:
                shutil.copy2(log_src, archive_dir / "previous.log")
            except Exception:
                pass
        meta = {
            "schema": 1,
            "kind": "arrayreader.update.launcher.archive",
            "archived_utc": datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reason_code": (inspection or {}).get("code", ""),
            "reason_detail": (inspection or {}).get("detail", ""),
            "identity": identity,
            "launch_token": token,
            "moved": moved,
        }
        _atomic_write_json(archive_dir / "archive.json", meta)
        return {"ok": True, "archive_dir": str(archive_dir), "moved": moved, "reason_code": meta["reason_code"]}
    except H.HandoffError:
        raise
    except Exception as exc:
        raise H.HandoffError("could not archive ended handoff record: " + type(exc).__name__ + ": " + str(exc), "handoff_archive_failed") from exc


def _lock_active(paths, timeout: float, *, plan=None, app_dir=None, now=None, mutex_probe=None) -> bool:
    # ZH: 只读判断已有交接是否仍需保护；active/uncertain/foreign 均保持保护，已确认结束则不再阻挡。不再因“曾启动安装器”或文件年龄直接返回 True。 EN: Read-only protection check; active/uncertain/foreign keep protection, confirmed-ended records do not block. Never returns True merely because an installer was once started or files are recent.
    inspection = _inspect_handoff_impl(paths, timeout=timeout, plan=plan, app_dir=app_dir, now=now, mutex_probe=mutex_probe)
    return inspection.get("state") in ("active", "uncertain", "foreign")


def _acquire_launch_lock(paths, plan: dict, pid: int, timeout: float, *, app_dir=None, now=None, mutex_probe=None):
    # ZH: 在 OS 级交接互斥与线程锁保护下检查旧记录；active 同计划复用、不同计划冲突，uncertain/foreign 保留保护，仅对确认结束的记录按所有者归档后建立新锁。 mutex_probe 可让调用方声明自己已持有根互斥（此时不能再把它误判为监视器仍持有）。 EN: Check the existing record under the OS handoff guard and thread lock; active same-plan is reused, different plan conflicts, uncertain/foreign keep protection, and only confirmed-ended records are owner-archived before a new lock is written. mutex_probe lets a caller that already owns the root mutex avoid mistaking its own handle for a live monitor.
    inspection = _inspect_handoff_impl(paths, timeout=timeout, plan=plan, app_dir=app_dir, now=now, mutex_probe=mutex_probe)
    state_kind = inspection.get("state")
    if state_kind == "active":
        lock = _read_json_stable(paths["lock"]) or {}
        state = _read_json_stable(paths["state"]) or {}
        if inspection.get("same_plan"):
            return ("duplicate", (lock, state))
        err = H.HandoffError("another update handoff is already in progress; wait for it or close the running installer",
                             "handoff_in_progress", detail="%s (%s)" % (paths["state"], inspection.get("code") or ""))
        err.inspection = inspection
        err.state_path = str(paths["state"])
        raise err
    if state_kind == "uncertain":
        err = H.HandoffError("the previous update handoff cannot be classified safely; re-check or view details before retrying",
                             "handoff_uncertain", detail="%s (%s): %s" % (paths["state"], inspection.get("code") or "", inspection.get("detail") or ""))
        err.inspection = inspection
        err.state_path = str(paths["state"])
        raise err
    if state_kind == "foreign":
        err = H.HandoffError("an existing update handoff belongs to another application instance or directory; it is preserved",
                             "handoff_foreign", detail=str(paths["state"]))
        err.inspection = inspection
        err.state_path = str(paths["state"])
        raise err
    if state_kind == "ended":
        _archive_handoff(paths, inspection, now=now)
    current_app = H.canonical_app_dir(H.default_target_app_dir() if app_dir is None else app_dir)
    token = secrets.token_hex(16)
    mutex_name = _handoff_mutex_name(paths)
    lock_doc = {
        "schema": LAUNCHER_SCHEMA,
        "kind": LAUNCHER_LOCK_KIND,
        "identity": plan["identity"],
        "original_pid": pid,
        "launcher_pid": None,
        "launcher_create_time_utc": "",
        "launcher_exe": "",
        "timeout_seconds": float(timeout),
        "created_utc": _utc_now_text(),
        "script_path": str(paths["script"]),
        "config_path": str(paths["config"]),
        "state_path": str(paths["state"]),
        "log_path": str(paths["log"]),
        "handoff_root": str(paths["root"]),
        "app_dir": current_app,
        "target_app_dir": current_app,
        "launch_token": token,
        "mutex_name": mutex_name,
        # ZH: publishing=已取得互斥并写锁但脚本/参数/状态尚未发布完成；prepared=已发布状态待启动；launched=已释放启动调用。供并发等待方辨别瞬时发布与持久损坏。 EN: publishing=guard held and lock written but script/args/state not yet published; prepared=state published awaiting spawn; launched=spawn returned. Lets concurrent waiters distinguish transient publication from persistent corruption.
        "stage": "publishing",
    }
    try:
        _atomic_write_json(paths["lock"], lock_doc)
    except Exception as exc:
        raise H.HandoffError("could not create the update handoff lock: %s" % (exc,), "launcher_lock_failed") from exc
    return ("started", lock_doc)


def _publication_baseline(paths):
    "ZH: 记录启动前锁/状态快照，用于辨别等待期间出现了新的交接发布，还是上一代残留未变。 EN: Snapshot lock/state before waiting so a newly published handoff can be distinguished from unchanged previous-generation residue."
    lock_status, lock, _ = _inspect_read_json(paths["lock"])
    state_status, state, _ = _inspect_read_json(paths["state"])
    lock_doc = lock if lock_status == "ok" and isinstance(lock, dict) else {}
    state_doc = state if state_status == "ok" and isinstance(state, dict) else {}
    return {
        "lock_present": bool(lock_status == "ok"),
        "state_present": bool(state_status == "ok"),
        "lock_token": str(lock_doc.get("launch_token") or ""),
        "state_token": str(state_doc.get("launch_token") or ""),
        "lock_identity": str(lock_doc.get("identity") or ""),
        "state_identity": str(state_doc.get("identity") or ""),
        "status": str(state_doc.get("status") or "").strip().lower(),
        "stage": str(lock_doc.get("stage") or "").strip().lower(),
        "confirmation": str(lock_doc.get("confirmation") or "").strip().lower(),
    }


def _peer_publication_snapshot(paths, *, plan, app_dir, timeout, now, baseline, mutex_probe=None):
    "ZH: 在另一实例持有命名互斥时读取一致快照：将“状态已写/未写/上一代残留”的瞬时状态与可确认的活动任务分开；不修改任何文件。 EN: Read a consistent snapshot while another instance holds the named mutex: separates transient publication/previous-generation residue from a confirmable active task; modifies nothing."
    lock_status, lock, lock_err = _inspect_read_json(paths["lock"])
    state_status, state, state_err = _inspect_read_json(paths["state"])
    lock_doc = lock if lock_status == "ok" and isinstance(lock, dict) else {}
    state_doc = state if state_status == "ok" and isinstance(state, dict) else {}
    with_mutex = _inspect_handoff_impl(paths, timeout=timeout, plan=plan, app_dir=app_dir, now=now, mutex_probe=mutex_probe)
    # Record semantics ignoring our own/other guard handle; the mutex itself is still rechecked by the caller.
    base = _inspect_handoff_impl(paths, timeout=timeout, plan=plan, app_dir=app_dir, now=now, mutex_probe=lambda _name: False)
    lock_token = str(lock_doc.get("launch_token") or "")
    state_token = str(state_doc.get("launch_token") or "")
    schema2_tokens = bool(lock_token and state_token and lock_token == state_token)
    legacy_same = bool(not lock_token and not state_token and lock_status == "ok" and state_status == "ok"
                       and lock_doc.get("identity") and lock_doc.get("identity") == state_doc.get("identity"))
    consistent = bool(schema2_tokens or legacy_same)
    status = str(state_doc.get("status") or "").strip().lower()
    stage = str(lock_doc.get("stage") or "").strip().lower()
    active_statuses = ("starting", "waiting", "installer_started")
    launcher_pid = lock_doc.get("launcher_pid") if type(lock_doc.get("launcher_pid")) is int and lock_doc.get("launcher_pid") > 0 else None
    if not launcher_pid:
        launcher_pid = state_doc.get("launcher_pid") if type(state_doc.get("launcher_pid")) is int and state_doc.get("launcher_pid") > 0 else None
    # ZH: 若带真实互斥探测的检查本身不确定（例如权限不足），不得把忽略互斥得到的“活动”当作可复用/可判终态；保持保护。 EN: When the inspection with the real mutex probe is itself uncertain (e.g. access denied), never treat an active/terminal classification that ignores the mutex as reusable or terminal; keep protection.
    mutex_verification_uncertain = bool(with_mutex.get("state") == "uncertain")
    record_active = bool(consistent and status in active_statuses and base.get("state") == "active" and not mutex_verification_uncertain)
    active_same = bool(record_active and base.get("same_plan"))
    active_other = bool(record_active and not active_same)
    base_code = str(base.get("code") or "")
    base_state = str(base.get("state") or "")
    failed = bool(consistent and not mutex_verification_uncertain and base_state == "ended" and (base_code == "ended_failed" or status in ("failed", "launcher_failed", "installer_monitor_failed")))
    cancelled = bool(consistent and not mutex_verification_uncertain and base_state == "ended" and (base_code == "ended_cancelled" or status in ("cancelled", "canceled")))
    finished = bool(consistent and not mutex_verification_uncertain and base_state == "ended" and (base_code in ("ended_installer_finished", "ended_installer_exited_after_start", "ended_installer_monitor_lost")
                                                              or status in ("installer_finished", "installer_exited", "completed")))
    ended = bool(consistent and not mutex_verification_uncertain and base_state == "ended")
    launched = bool(launcher_pid or stage in ("launched", "confirmed") or status in ("waiting", "installer_started", "installer_finished", "installer_exited", "completed", "cancelled", "canceled"))
    # ZH: confirmed 表示发布方已确认监视器/安装器启动（状态 waiting/installer_started 或锁阶段 confirmed），而不只是 spawn 已返回；等待方在发布方持锁期间只对 confirmed 返回复用，其余继续有界等待。 EN: confirmed means the publisher confirmed the monitor/installer started (status waiting/installer_started or lock stage confirmed), not merely that spawn returned; while the publisher holds the mutex, waiters reuse only confirmed records and keep waiting otherwise within the bounded window.
    confirmation = str(lock_doc.get("confirmation") or "").strip().lower()
    cancel_token_lock = str(lock_doc.get("cancel_token") or "")
    signal_token = lock_token or state_token
    signal_marked = bool(signal_token and _cancel_marker_present(paths, signal_token))
    cancel_marked = bool(consistent and ((lock_token and cancel_token_lock == lock_token) or signal_marked))
    stale_attempt = bool(consistent and (cancel_marked
                                        or status in ("cancelled", "canceled", "failed", "launcher_failed", "installer_monitor_failed")
                                        or confirmation in ("cancelled", "failed")))
    confirmed = bool(consistent and not stale_attempt and (status in ("waiting", "installer_started", "installer_finished", "installer_exited", "completed") or stage == "confirmed"))
    confirmation_pending = bool(consistent and confirmation == "pending" and not confirmed)
    current = {"lock_present": bool(lock_status == "ok"), "state_present": bool(state_status == "ok"),
               "lock_token": lock_token, "state_token": state_token,
               "lock_identity": str(lock_doc.get("identity") or ""), "state_identity": str(state_doc.get("identity") or ""),
               "status": status, "stage": stage, "confirmation": confirmation}
    changed_keys = [k for k in ("lock_present", "state_present", "lock_token", "state_token", "lock_identity", "state_identity", "status", "stage", "confirmation")
                    if current.get(k) != (baseline or {}).get(k)]
    return {
        "with_mutex": with_mutex,
        "base": base,
        "lock": lock_doc,
        "state": state_doc,
        "lock_status": lock_status,
        "state_status": state_status,
        "lock_error": lock_err,
        "state_error": state_err,
        "consistent": consistent,
        "status": status,
        "stage": stage,
        "launcher_pid": launcher_pid,
        "record_active": record_active,
        "active_same": active_same,
        "active_other": active_other,
        "preparing": bool(record_active and active_same and (not launched or confirmation_pending or stale_attempt)),
        "launched": launched,
        "confirmed": confirmed,
        "confirmation": confirmation,
        "confirmation_pending": confirmation_pending,
        "cancel_marked": cancel_marked,
        "stale_attempt": stale_attempt,
        "failed": failed,
        "cancelled": cancelled,
        "finished": finished,
        "ended": ended,
        "foreign": bool(consistent and base_state == "foreign"),
        "uncertain": bool(base_state == "uncertain" or mutex_verification_uncertain),
        "mutex_verification_uncertain": mutex_verification_uncertain,
        "peer_changed": bool(changed_keys),
        "changed_keys": changed_keys,
    }


def _previous_handoff_failed_error(paths, snapshot, detail_extra=""):
    "ZH: 同计划等待方看到并发尝试已失败/取消/未完成发布时返回明确失败（不是复用成功，也不自动替它重试）。 EN: Explicit failure for a same-plan waiter when the concurrent attempt failed/cancelled/never completed publication; never reports reuse success or auto-retries for it."
    base = dict((snapshot or {}).get("base") or {})
    if base.get("state") not in ("ended", "uncertain"):
        base.update({"state": "ended", "code": "ended_previous_attempt",
                     "detail": "concurrent handoff attempt ended without a reusable active record"})
    msg = "the concurrent update handoff attempt ended before this request could confirm a running task; retry from this window"
    if detail_extra:
        msg += " (" + str(detail_extra) + ")"
    err = H.HandoffError(msg, "handoff_previous_failed",
                         detail="%s (%s)" % (paths["state"], base.get("code") or ""))
    err.inspection = base
    err.state_path = str(paths["state"])
    err.previous_code = str(base.get("code") or "")
    return err


def _duplicate_result(plan: dict, paths, state: dict, *, lock=None, inspection=None, outcome=None, waited_seconds=None) -> dict:
    "ZH: 复用/准备结果绝不代表本窗口获准退出：outcome=reused 表示现有任务已启动可绑定进度，preparing 表示同计划独占方仍在发布/未确认启动；exit_allowed 恒 False。 EN: Reuse/preparing results never authorise this window to exit: outcome=reused means an existing task launched (bind progress), preparing means the same-plan owner is still publishing/not yet confirmed; exit_allowed is always False."
    state = dict(state) if isinstance(state, dict) else {}
    lock = dict(lock) if isinstance(lock, dict) else {}
    launcher_pid = state.get("launcher_pid") if type(state.get("launcher_pid")) is int and state.get("launcher_pid") > 0 else None
    if not launcher_pid:
        launcher_pid = lock.get("launcher_pid") if type(lock.get("launcher_pid")) is int and lock.get("launcher_pid") > 0 else None
    status = str(state.get("status") or "").strip().lower()
    stage = str(lock.get("stage") or "").strip().lower()
    confirmation = str(lock.get("confirmation") or "").strip().lower()
    ready_status = status in LAUNCHER_READY_STATUSES
    token_any = str(lock.get("launch_token") or state.get("launch_token") or "")
    cancel_marked = bool((lock.get("cancel_token") and str(lock.get("cancel_token")) == str(lock.get("launch_token") or ""))
                         or (token_any and _cancel_marker_present(paths, token_any)))
    stale_attempt = bool(status in ("cancelled", "canceled", "failed", "launcher_failed", "installer_monitor_failed")
                         or confirmation in ("cancelled", "failed") or cancel_marked)
    pending_confirmation = bool(confirmation == "pending" and not ready_status and stage != "confirmed")
    launched_hint = bool((launcher_pid or stage in ("launched", "confirmed") or ready_status) and not pending_confirmation and not stale_attempt)
    if stale_attempt:
        outcome = "preparing"
    elif outcome not in ("reused", "preparing"):
        outcome = "reused" if launched_hint else "preparing"
    preparing_flag = bool(outcome == "preparing")
    already_started = bool((not preparing_flag) and not pending_confirmation and not stale_attempt and (launched_hint or status not in ("", "starting")))
    log_path = state.get("log_path") or lock.get("log_path") or str(paths["log"])
    res = {
        "ok": True,
        "started": False,
        "duplicate": True,
        "already_started": already_started,
        "outcome": outcome,
        "reused": not preparing_flag,
        "preparing": preparing_flag,
        "exit_allowed": False,
        "confirmed_started": bool(already_started),
        "confirmation": confirmation,
        "confirmation_pending": pending_confirmation,
        "stale_attempt": stale_attempt,
        "identity": plan["identity"],
        "installer_path": plan["installer_path"],
        "filename": plan["filename"],
        "version": plan.get("version", ""),
        "original_pid": state.get("original_pid") if state.get("original_pid") is not None else lock.get("original_pid"),
        "launcher_pid": launcher_pid,
        "installer_pid": state.get("installer_pid"),
        "status": status or ("starting" if preparing_flag else ""),
        "stage": stage,
        "code": state.get("code", ""),
        "message": state.get("message", ""),
        "updated_utc": state.get("updated_utc", ""),
        "script_path": str(paths["script"]),
        "config_path": str(paths["config"]),
        "state_path": str(paths["state"]),
        "log_path": log_path,
        "recovery_path": plan["installer_path"],
    }
    if isinstance(inspection, dict):
        res["inspection_code"] = str(inspection.get("code") or "")
        res["inspection_state"] = str(inspection.get("state") or "")
    if waited_seconds is not None:
        res["waited_seconds"] = round(float(waited_seconds), 3)
    return res


def _handoff_paths_from_root(root):
    r = Path(root)
    return {"root": r, "script": r / SCRIPT_NAME, "config": r / CONFIG_NAME,
            "state": r / STATE_NAME, "lock": r / LOCK_NAME, "log": r / LOG_NAME,
            "close_request": H.close_request_path(), "close_ack": H.close_ack_path()}


def _handoff_paths_from_launch_info(info):
    if not isinstance(info, dict):
        return None
    root = info.get("handoff_root")
    if not root:
        sp = info.get("state_path")
        root = str(Path(sp).parent) if sp else ""
    if not root:
        return None
    return _handoff_paths_from_root(root)


def _cancel_validate_common(doc, *, kind, token, identity="", original_pid=None, launcher_pid=None):
    if not isinstance(doc, dict):
        return False, "not_object"
    if str(doc.get("kind") or "") != kind:
        return False, "kind_mismatch"
    if str(doc.get("launch_token") or "") != str(token or ""):
        return False, "token_mismatch"
    ident = str(doc.get("identity") or "")
    if identity and ident and ident != str(identity):
        return False, "identity_mismatch"
    orig = doc.get("original_pid")
    if original_pid and type(orig) is int and orig != int(original_pid):
        return False, "original_pid_mismatch"
    lp = doc.get("launcher_pid")
    if launcher_pid is not None and type(lp) is int and lp != int(launcher_pid):
        return False, "launcher_pid_mismatch"
    return True, ""


def _cancel_signal_info(paths, token, *, identity="", original_pid=None, launcher_pid=None):
    "ZH: 读取本代取消信号；存在即代表撤回意图（损坏/不可读/不一致也保守保护，但不作为确认成功的唯一依据）。 EN: Read this generation cancellation signal; existence means withdrawal intent (corrupt/unreadable/inconsistent still protects conservatively but is not by itself proof of confirmed cancellation)."
    p = _cancel_signal_path(paths, token)
    if p is None:
        return {"present": False, "status": "invalid", "valid": False, "reason": "unsafe_token", "doc": {}}
    st, doc, err = _inspect_read_json(p)
    if st == "missing":
        return {"present": False, "status": st, "valid": False, "reason": "missing", "doc": {}}
    if st != "ok":
        return {"present": True, "status": st, "valid": False, "reason": "signal_" + st, "doc": {}, "error": err}
    ok, why = _cancel_validate_common(doc, kind=CANCEL_SIGNAL_KIND, token=token, identity=identity,
                                      original_pid=original_pid, launcher_pid=launcher_pid)
    return {"present": True, "status": st, "valid": bool(ok), "reason": "" if ok else why,
            "doc": doc if isinstance(doc, dict) else {}}


def _cancel_ack_info(paths, token, *, identity="", original_pid=None, launcher_pid=None):
    "ZH: 读取启动器写入的取消确认；严格核对 kind、token、身份、父 PID 与启动器 PID。 EN: Read the launcher-written cancellation acknowledgement; strictly verify kind, token, identity, parent PID and launcher PID."
    p = _cancel_ack_path(paths, token)
    if p is None:
        return {"present": False, "status": "invalid", "valid": False, "reason": "unsafe_token", "doc": {}}
    st, doc, err = _inspect_read_json(p)
    if st == "missing":
        return {"present": False, "status": st, "valid": False, "reason": "missing", "doc": {}}
    if st != "ok":
        return {"present": True, "status": st, "valid": False, "reason": "ack_" + st, "doc": {}, "error": err}
    ok, why = _cancel_validate_common(doc, kind=CANCEL_ACK_KIND, token=token, identity=identity,
                                      original_pid=original_pid, launcher_pid=launcher_pid)
    if ok:
        if launcher_pid is not None and doc.get("launcher_pid") != launcher_pid:
            ok, why = False, "launcher_pid_missing_or_mismatch"
        if original_pid and doc.get("original_pid") != int(original_pid):
            ok, why = False, "original_pid_missing_or_mismatch"
        if identity and str(doc.get("identity") or "") != str(identity):
            ok, why = False, "identity_missing_or_mismatch"
        if str(doc.get("status") or "").strip().lower() not in ("cancelled", "canceled"):
            ok, why = False, "status_not_cancelled"
    return {"present": True, "status": st, "valid": bool(ok), "reason": "" if ok else why,
            "installer_started": bool(doc.get("installer_started")) if isinstance(doc, dict) else False,
            "doc": doc if isinstance(doc, dict) else {}}


def _apply_cancel_request(paths, plan, pid, launch_token, launcher_pid, log_path, reason):
    "ZH: 取消请求的非阻塞写入核心：先写独立取消信号（不依赖 lock/state），再尽力快速写 cancelled 状态与 lock cancel_token；每项最多约 30–60ms，失败不阻塞并返回实际写入结果。不杀进程、不删锁、不覆盖异主。 EN: Non-blocking core for a cancellation request: write the independent cancel signal first (independent of lock/state), then best-effort quick writes of cancelled state and lock cancel_token (~30–60ms each). Never blocks, kills processes, deletes locks or overwrites foreign ownership."
    token = str(launch_token or "")
    expected_original = int(pid)
    identity = str((plan or {}).get("identity") or "")
    out = {"requested": False, "confirmed": False, "signal_written": False, "signal_existing": False,
           "state_written": False, "lock_written": False, "ownership_changed": False,
           "already_started": False, "started": False, "state_status": "", "lock_read": "", "state_read": "",
           "error": "", "reason": str(reason or "user_cancel")}
    if not isinstance(paths, dict) or not _safe_token(token) or type(launcher_pid) is not int or launcher_pid <= 0:
        out["error"] = "invalid_launch_info"
        return out
    lock_st, lock_doc, _ = _inspect_read_json(paths["lock"])
    state_st, state_doc, _ = _inspect_read_json(paths["state"])
    out["lock_read"] = lock_st
    out["state_read"] = state_st
    lock_ok = bool(lock_st == "ok" and isinstance(lock_doc, dict))
    state_ok = bool(state_st == "ok" and isinstance(state_doc, dict))
    lock_token = str(lock_doc.get("launch_token") or "") if lock_ok else ""
    state_token = str(state_doc.get("launch_token") or "") if state_ok else ""
    lock_lp = lock_doc.get("launcher_pid") if lock_ok else None
    lock_owned = bool(lock_ok and lock_token == token and lock_lp in (None, launcher_pid))
    state_matches = bool(state_ok and state_token == token
                         and (not identity or str(state_doc.get("identity") or "") == identity)
                         and (state_doc.get("original_pid") in (None, expected_original)))
    state_status = str(state_doc.get("status") or "").strip().lower() if state_ok else ""
    out["state_status"] = state_status
    if state_matches and (state_status in ("installer_started", "installer_finished", "installer_exited", "completed")
                          or state_doc.get("installer_pid") or state_doc.get("installer_tree")):
        out["already_started"] = True
        out["started"] = True
        return out
    if (lock_ok and lock_token != token) or (state_ok and state_token != token):
        out["ownership_changed"] = True
    sig = _cancel_signal_info(paths, token, identity=identity, original_pid=expected_original, launcher_pid=launcher_pid)
    out["signal_existing"] = bool(sig.get("present"))
    if not out["signal_existing"]:
        sig_path = _cancel_signal_path(paths, token)
        doc = {"schema": 1, "kind": CANCEL_SIGNAL_KIND, "identity": identity, "launch_token": token,
               "launcher_pid": launcher_pid, "original_pid": expected_original,
               "reason": str(reason or "user_cancel"), "requested_utc": _utc_now_text(),
               "requester_pid": os.getpid()}
        out["signal_written"] = bool(sig_path is not None and _quick_write_json(sig_path, doc, attempts=4, delay=0.015))
    can_state = bool((not out["ownership_changed"]) and (state_matches or state_st == "missing")
                     and (lock_owned or lock_st == "missing" or state_matches) and not out["already_started"])
    if can_state:
        prev = state_doc if state_matches else {}
        base = _initial_state(plan, expected_original, log_path, launcher_pid, launch_token=token,
                              mutex_name=str(lock_doc.get("mutex_name") or "") if lock_ok else "",
                              app_dir=str(lock_doc.get("app_dir") or "") if lock_ok else "",
                              target_app_dir=str(lock_doc.get("target_app_dir") or "") if lock_ok else "",
                              handoff_root=str(paths["root"]))
        if state_matches:
            for k in ("monitor_pid", "monitor_create_time_utc", "monitor_exe", "installer_pid",
                      "installer_create_time_utc", "installer_exe", "installer_tree", "job_tracking"):
                if prev.get(k) not in (None, "", []):
                    base[k] = prev.get(k)
        base.update({"status": "cancelled",
                     "code": str(reason or "cancelled_by_owner"),
                     "message": "handoff cancelled by owner",
                     "updated_utc": _utc_now_text()})
        try:
            _atomic_write_json(paths["state"], base, attempts=2, delay=0.015)
            out["state_written"] = True
        except Exception:
            out["state_written"] = False
    if lock_owned and not out["ownership_changed"]:
        out["lock_written"] = _mark_lock_fields(paths, token, launcher_pid, attempts=2, delay=0.015,
                                                confirmation="cancelled", cancel_token=token,
                                                cancel_requested=True, cancel_reason=str(reason or "cancelled_by_owner"),
                                                cancelled_utc=_utc_now_text())
    existing_lock_cancel = bool(lock_ok and str(lock_doc.get("cancel_token") or "") == token)
    out["requested"] = bool(out["signal_existing"] or out["signal_written"] or out["lock_written"] or existing_lock_cancel)
    return out


def _mark_lock_fields(paths, launch_token, launcher_pid=None, *, attempts: int = 80, delay: float = 0.025, **fields):
    """ZH: 仅在 lock 仍属于本次 launch_token 时更新确认/取消字段；可指定有界写入重试（取消路径用短重试）。 EN: Update confirmation/cancel fields only while the lock still belongs to this launch_token; bounded write retries are configurable (short retries on cancellation)."""
    try:
        cur = _read_json_stable(paths["lock"]) or {}
    except Exception:
        return False
    if not isinstance(cur, dict) or str(cur.get("launch_token") or "") != str(launch_token or ""):
        return False
    if launcher_pid is not None and cur.get("launcher_pid") not in (None, launcher_pid):
        return False
    for k, v in fields.items():
        if v is None:
            cur.pop(k, None)
        else:
            cur[k] = v
    try:
        _atomic_write_json(paths["lock"], cur, attempts=attempts, delay=delay)
        return True
    except Exception:
        return False


def _mark_attempt_terminal(paths, plan, pid, launch_token, launcher_pid, log_path, code, message, *, cancel=False, fast=False):
    """ZH: 仅在 token/归属仍匹配时写入 failed/cancelled 状态与取消标记；取消走独立信号+快速写入并检查结果，失败/取消均不删锁、不杀进程。 EN: Write failed/cancelled state and cancellation markers only while token/ownership still match; cancellation uses the independent signal + quick writes and reports actual results; never deletes locks or kills processes."""
    if cancel:
        res = _apply_cancel_request(paths, plan, pid, launch_token, launcher_pid, log_path, str(code or "cancelled_by_owner"))
        return bool(res.get("requested") or res.get("confirmed"))
    lock_st, lock, _ = _inspect_read_json(paths["lock"])
    if lock_st != "ok" or not isinstance(lock, dict) or str(lock.get("launch_token") or "") != str(launch_token or ""):
        return False
    if launcher_pid is not None and lock.get("launcher_pid") not in (None, launcher_pid):
        return False
    state_st, prev, _ = _inspect_read_json(paths["state"])
    prev = prev if (state_st == "ok" and isinstance(prev, dict)) else {}
    base = _initial_state(plan, int(pid), log_path, launcher_pid, launch_token=launch_token,
                          mutex_name=str(lock.get("mutex_name") or ""),
                          app_dir=str(lock.get("app_dir") or ""),
                          target_app_dir=str(lock.get("target_app_dir") or ""),
                          handoff_root=str(paths["root"]))
    if str(prev.get("launch_token") or "") == str(launch_token):
        for k in ("monitor_pid", "monitor_create_time_utc", "monitor_exe", "installer_pid",
                  "installer_create_time_utc", "installer_exe", "installer_tree", "job_tracking"):
            if prev.get(k) not in (None, "", []):
                base[k] = prev.get(k)
    base.update({"status": "failed",
                 "code": str(code or "launcher_failed"),
                 "message": str(message or "update launcher failed"),
                 "updated_utc": _utc_now_text()})
    try:
        if fast:
            _atomic_write_json(paths["state"], base, attempts=3, delay=0.015)
        else:
            _atomic_write_json(paths["state"], base)
    except Exception:
        return False
    _mark_lock_fields(paths, launch_token, launcher_pid, attempts=(2 if fast else 80), delay=(0.015 if fast else 0.025),
                      confirmation="failed", failed_code=str(code or "launcher_failed"), failed_utc=_utc_now_text())
    return True


def check_cancel_confirmation(launch_info, *, plan=None, pid=None):
    "ZH: 独立核对取消是否已被启动器确认：必须看到本代取消标记/确认文件，且启动器已退出、无安装器启动证据；仅 JSON 写 cancelled 不足以确认。安装器已启动时返回 started，绝不声称已停止。 EN: Independently verify whether cancellation was confirmed by the launcher: requires this generation cancel marker/ack plus a dead launcher and no installer-start evidence; a cancelled JSON text alone is insufficient. Returns started when the installer already started and never claims it was stopped."
    paths = _handoff_paths_from_launch_info(launch_info)
    out = {"decision": "pending", "confirmed": False, "started": False, "installer_started": False,
           "launcher_alive": None, "ack_valid": False, "ack_present": False, "signal_present": False,
           "signal_valid": False, "lock_cancel": False, "lock_read": "", "state_read": "", "state_status": "",
           "reason": "", "code": "", "launcher_pid": None, "original_pid": None,
           "cancel_signal_path": "", "cancel_ack_path": ""}
    if paths is None:
        out.update(decision="invalid", reason="missing_paths")
        return out
    token = str(launch_info.get("launch_token") or "")
    launcher_pid = launch_info.get("launcher_pid") if type(launch_info.get("launcher_pid")) is int and launch_info.get("launcher_pid") > 0 else None
    expected_original = int(pid if pid is not None else (launch_info.get("original_pid") or 0))
    identity = str((plan or {}).get("identity") or launch_info.get("identity") or "")
    out.update({"launcher_pid": launcher_pid, "original_pid": expected_original,
                "cancel_signal_path": str(_cancel_signal_path(paths, token) or ""),
                "cancel_ack_path": str(_cancel_ack_path(paths, token) or "")})
    if not token or not _safe_token(token) or not launcher_pid or expected_original <= 0:
        out.update(decision="invalid", reason="invalid_launch_info")
        return out
    lock_st, lock_doc, _ = _inspect_read_json(paths["lock"])
    state_st, state_doc, _ = _inspect_read_json(paths["state"])
    out["lock_read"] = lock_st
    out["state_read"] = state_st
    lock_ok = bool(lock_st == "ok" and isinstance(lock_doc, dict))
    state_ok = bool(state_st == "ok" and isinstance(state_doc, dict))
    state_token = str(state_doc.get("launch_token") or "") if state_ok else ""
    state_matches = bool(state_ok and state_token == token
                         and (not identity or str(state_doc.get("identity") or "") == identity)
                         and (state_doc.get("original_pid") in (None, expected_original)))
    state_status = str(state_doc.get("status") or "").strip().lower() if state_ok else ""
    out["state_status"] = state_status
    installer_started = bool(state_matches and (state_status in ("installer_started", "installer_finished", "installer_exited", "completed")
                                               or state_doc.get("installer_pid") or state_doc.get("installer_tree")))
    ack = _cancel_ack_info(paths, token, identity=identity, original_pid=expected_original, launcher_pid=launcher_pid)
    out["ack_present"] = bool(ack.get("present"))
    out["ack_valid"] = bool(ack.get("valid"))
    if ack.get("installer_started") is True:
        installer_started = True
    sig = _cancel_signal_info(paths, token, identity=identity, original_pid=expected_original, launcher_pid=launcher_pid)
    out["signal_present"] = bool(sig.get("present"))
    out["signal_valid"] = bool(sig.get("valid"))
    lock_cancel = bool(lock_ok and str(lock_doc.get("launch_token") or "") == token
                       and str(lock_doc.get("cancel_token") or "") == token)
    out["lock_cancel"] = lock_cancel
    cancel_marker = bool(out["signal_present"] or lock_cancel)
    out["installer_started"] = bool(installer_started)
    if installer_started:
        out.update(decision="started", started=True, reason="installer_started")
        return out
    probe = _probe_process(launcher_pid)
    alive = probe.get("alive")
    out["launcher_alive"] = alive
    ack_ok = bool(out["ack_valid"] and ack.get("installer_started") is not True)
    if ack_ok:
        if alive is False:
            out.update(decision="confirmed", confirmed=True, reason="cancel_ack_launcher_exited")
            return out
        if alive is True:
            out.update(decision="pending", reason="cancel_ack_launcher_exiting")
            return out
        out.update(decision="pending", reason="cancel_ack_launcher_unknown")
        return out
    if cancel_marker and alive is False and state_matches:
        out.update(decision="confirmed", confirmed=True, reason="cancel_marker_launcher_exited")
        return out
    if alive is True:
        reason = "launcher_running"
    elif alive is None:
        reason = "launcher_unknown"
    elif not cancel_marker:
        reason = "cancel_not_delivered"
    elif not state_matches:
        if state_st == "missing":
            reason = "state_missing"
        elif state_st != "ok":
            reason = "state_" + state_st
        else:
            reason = "state_ownership_mismatch"
    else:
        reason = "awaiting_confirmation"
    out.update(decision="pending", reason=reason)
    return out


def _evaluate_launch_readiness(paths, *, proc=None, plan, pid, launch_token, launcher_pid, log_path=None):
    """ZH: 判断本次启动器是否已对本任务给出可信就绪反馈。只认本代 token、身份、父进程、启动器归属与锁/参数一致且状态为 waiting（或已进入后续阶段）；starting/缺失/旧代/失败/取消/矛盾返回均不授权退出。 EN: Decide whether this attempt received trusted readiness: same-generation token, identity, parent PID, launcher ownership, matching lock/config, and status waiting (or a later stage). starting/missing/old-generation/failed/cancelled/contradictory records never authorise exit."""
    expected_token = str(launch_token or "")
    expected_identity = str((plan or {}).get("identity") or "")
    expected_original = int(pid)
    expected_launcher = launcher_pid if type(launcher_pid) is int and launcher_pid > 0 else None
    lock_read, lock_doc, _lock_err = _inspect_read_json(paths["lock"])
    state_read, state_doc, _state_err = _inspect_read_json(paths["state"])
    try:
        config = _read_json_stable(paths["config"]) or {}
    except Exception:
        config = {}
    lock = lock_doc if (lock_read == "ok" and isinstance(lock_doc, dict)) else {}
    state = state_doc if (state_read == "ok" and isinstance(state_doc, dict)) else {}
    lock = lock if isinstance(lock, dict) else {}
    state = state if isinstance(state, dict) else {}
    config = config if isinstance(config, dict) else {}
    status = str(state.get("status") or "").strip().lower()
    code = str(state.get("code") or "")
    message = str(state.get("message") or "")
    # Process liveness / exit code (never kills anything).
    exit_code = None
    proc_alive = None
    ownership_probe = ""
    if proc is not None:
        exit_code = _proc_poll(proc)
        proc_alive = exit_code is None
    elif expected_launcher:
        probe = _probe_process(expected_launcher)
        if probe.get("alive") is True:
            proc_alive = True
            rec_ct = str(lock.get("launcher_create_time_utc") or "")
            rec_exe = str(lock.get("launcher_exe") or "")
            got_ct = str(probe.get("create_time_utc") or "")
            got_exe = str(probe.get("exe") or "")
            if rec_ct and got_ct:
                a = _as_utc_epoch(rec_ct)
                b = _as_utc_epoch(got_ct)
                if a is not None and b is not None and abs(a - b) > 2.0:
                    proc_alive = "mismatch"
                    ownership_probe = "create_time_mismatch"
            if proc_alive is True and rec_exe and got_exe and not _same_path(rec_exe, got_exe):
                proc_alive = "mismatch"
                ownership_probe = "image_mismatch"
        elif probe.get("alive") is False or probe.get("access") == "dead":
            proc_alive = False
            exit_code = -1
        else:
            proc_alive = None
    ltoken = str(lock.get("launch_token") or "")
    stoken = str(state.get("launch_token") or "")
    ctoken = str(config.get("launch_token") or "")
    lock_match = bool(expected_token and ltoken == expected_token
                      and str(lock.get("identity") or "") == expected_identity
                      and lock.get("original_pid") == expected_original
                      and (expected_launcher is None or lock.get("launcher_pid") == expected_launcher))
    config_match = bool(expected_token and ctoken == expected_token
                        and str(config.get("identity") or "") == expected_identity
                        and config.get("original_pid") == expected_original)
    state_token_match = bool(expected_token and stoken == expected_token)
    state_identity_match = bool(state and str(state.get("identity") or "") == expected_identity
                                and state.get("original_pid") == expected_original)
    # ZH: 启动器归属：优先核对 state.launcher_pid；若旧式/精简状态只写了 monitor_pid（真实脚本两者同为 $PID），也视为同一启动器归属；任一字段矛盾即拒绝。 EN: Launcher ownership: require state.launcher_pid normally; a legacy/minimal state that only carries monitor_pid (the real script writes both as $PID) still proves the same launcher; any contradictory field rejects.
    state_launcher_pid = state.get("launcher_pid")
    state_monitor_pid = state.get("monitor_pid")
    state_launcher_match = bool(expected_launcher and (state_launcher_pid == expected_launcher
                                                       or (state_launcher_pid in (None, "") and state_monitor_pid == expected_launcher)))
    state_schema_ok = bool(state and state.get("schema") == LAUNCHER_SCHEMA
                           and state.get("kind") in (None, LAUNCHER_STATE_KIND))
    installer_match = True
    if state:
        ip = str(state.get("installer_path") or "")
        if ip:
            installer_match = bool(_same_path(ip, plan.get("installer_path")))
    state_ready = bool(state_schema_ok and status in LAUNCHER_READY_STATUSES
                       and state_token_match and state_identity_match and state_launcher_match and installer_match)
    attribution_ready = bool(state_ready and lock_match and config_match and proc_alive != "mismatch")
    sig = _cancel_signal_info(paths, expected_token, identity=expected_identity, original_pid=expected_original, launcher_pid=expected_launcher)
    ack = _cancel_ack_info(paths, expected_token, identity=expected_identity, original_pid=expected_original, launcher_pid=expected_launcher)
    cancel_token = str(lock.get("cancel_token") or "")
    # ZH: 仅凭 state 中的 cancelled 文本不构成取消确认；必须有本代取消信号/旧 lock 取消标记/启动器确认，或启动器已退出且确认核对通过（由 check_cancel_confirmation 判定）。 EN: A cancelled JSON text in state alone is not confirmation; require this generation's cancel signal, legacy lock cancel marker, or a launcher ack (full confirmation is decided by check_cancel_confirmation).
    cancelled = bool((cancel_token and cancel_token == expected_token)
                     or sig.get("present")
                     or ack.get("valid"))
    state_failed = bool(state and state_token_match and state_identity_match and status in LAUNCHER_FAILED_STATUSES)
    installer_started_ready = bool(attribution_ready and status in ("installer_started", "installer_finished", "installer_exited", "completed"))
    state_path = str(paths["state"])
    log_path = str(log_path or paths["log"])
    out = {"decision": "pending", "reason": "", "status": status, "code": code, "message": message,
           "exit_code": exit_code, "proc_alive": proc_alive, "ownership_probe": ownership_probe,
           "state_ready": state_ready, "attribution_ready": attribution_ready,
           "lock_match": lock_match, "config_match": config_match,
           "state_token_match": state_token_match, "state_identity_match": state_identity_match,
           "state_launcher_match": state_launcher_match, "installer_match": installer_match,
           "lock_read": lock_read, "state_read": state_read, "cancel_signal_present": bool(sig.get("present")),
           "cancel_signal_valid": bool(sig.get("valid")), "cancel_signal_reason": str(sig.get("reason") or ""),
           "cancel_ack_valid": bool(ack.get("valid")), "cancel_ack_present": bool(ack.get("present")),
           "installer_started_ready": installer_started_ready,
           "launch_token": expected_token, "launcher_pid": expected_launcher,
           "original_pid": expected_original, "identity": expected_identity,
           "state": state, "lock": lock, "config": config,
           "state_path": state_path, "log_path": log_path}
    def _done(decision, reason):
        out["decision"] = decision
        out["reason"] = reason
        return out
    if proc_alive == "mismatch":
        return _done("invalid", "launcher_ownership_" + (ownership_probe or "mismatch"))
    # ZH: 安装器已实际启动的回执优先于取消标记，避免把已运行/已完成的安装误报为“已取消/已停止”。 EN: Installer-started evidence takes precedence over a cancel marker so a running/finished installer is never reported as cancelled/stopped.
    if installer_started_ready:
        return _done("ready", "readiness_" + status)
    if cancelled:
        return _done("cancelled", "cancel_marker")
    # ZH: 锁/状态读取失败或损坏不是“换主”；保持待确认/保护，不授权退出，也不归为旧代成功。 EN: Unreadable/corrupt lock/state is not proof of ownership takeover; stay pending/protected, never authorise exit and never classify as old-generation success.
    if state_read in ("unreadable", "corrupt", "unsafe"):
        return _done("pending", "state_" + state_read)
    if attribution_ready:
        return _done("ready", "readiness_" + status)
    if state_failed:
        return _done("failed", "state_failed")
    if lock_read in ("unreadable", "corrupt", "unsafe"):
        return _done("pending", "lock_" + lock_read)
    state_exists = Path(paths["state"]).exists()
    if proc_alive is False:
        code_out = "launcher_failed"
        msg_out = "update launcher exited before confirming readiness (exit=%s)" % (exit_code,)
        out["code"] = code_out
        out["message"] = msg_out
        return _done("exited", "launcher_exited_before_ready")
    if state and status in LAUNCHER_READY_STATUSES:
        reasons = []
        if not state_token_match:
            reasons.append("old_generation_state")
        if not state_identity_match:
            reasons.append("identity_mismatch")
        if not state_launcher_match:
            reasons.append("launcher_pid_mismatch")
        if not state_schema_ok:
            reasons.append("schema_or_kind_mismatch")
        if not installer_match:
            reasons.append("installer_path_mismatch")
        if not lock_match:
            reasons.append("lock_ownership_mismatch")
        if not config_match:
            reasons.append("config_ownership_mismatch")
        return _done("invalid", "contradictory_readiness:" + ",".join(reasons or ["unverified"]))
    if not state_exists:
        return _done("pending", "state_missing")
    if not state:
        return _done("pending", "state_unreadable_or_corrupt")
    if status in ("starting", ""):
        return _done("pending", "starting" if status else "status_missing")
    if status in LAUNCHER_FAILED_STATUSES:
        return _done("pending", "old_generation_failure")
    if status in LAUNCHER_CANCELLED_STATUSES:
        return _done("pending", "old_generation_cancelled")
    if not state_token_match:
        return _done("pending", "old_generation_state")
    return _done("pending", "status_" + (status or "unknown"))


def _confirm_launcher_started(paths, proc, confirm_timeout: float, plan: dict, pid: int, log_path, notify_fn):
    # ZH: 同步确认分支（供直接 API / 兼容调用）：只有收到本任务可信 waiting 就绪反馈才返回；提前失败/取消立即报错；超时拒绝退出并写入取消标记，避免遗留启动器在之后正常退出时安装。 EN: Synchronous confirmation branch (direct API/legacy callers): return only on trusted waiting readiness for this task; early failure/cancel raises; timeout refuses exit and writes a cancellation marker so no stale launcher installs on a later normal exit.
    if confirm_timeout <= 0:
        return None
    launch_token = ""
    try:
        launch_token = str((_read_json_stable(paths["lock"]) or {}).get("launch_token") or "")
    except Exception:
        launch_token = ""
    if not launch_token:
        try:
            launch_token = str((_read_json_stable(paths["config"]) or {}).get("launch_token") or "")
        except Exception:
            launch_token = ""
    launcher_pid = _proc_pid(proc)
    deadline = time.monotonic() + float(confirm_timeout)
    last = {}
    while True:
        ev = _evaluate_launch_readiness(paths, proc=proc, plan=plan, pid=pid, launch_token=launch_token,
                                        launcher_pid=launcher_pid, log_path=log_path)
        last = ev
        dec = str(ev.get("decision") or "")
        if dec == "ready":
            _append_log(log_path, "launcher readiness confirmed: %s for launch_token=%s" % (ev.get("reason") or "waiting", launch_token[:8]))
            return ev.get("state") or {}
        if dec == "failed":
            code = str(ev.get("code") or "launcher_failed")
            msg = str(ev.get("message") or "update launcher failed")
            _mark_attempt_terminal(paths, plan, pid, launch_token, launcher_pid, log_path, code, msg, cancel=False)
            raise _failure_error(msg, code, paths, plan, log_path, notify_fn)
        if dec == "cancelled":
            err = H.HandoffError("the update launcher was cancelled before readiness", "handoff_cancelled", detail=str(paths["state"]))
            err.state_path = str(paths["state"])
            raise err
        if dec == "exited":
            code = str(ev.get("code") or "launcher_failed")
            msg = str(ev.get("message") or "update launcher exited before readiness")
            _mark_attempt_terminal(paths, plan, pid, launch_token, launcher_pid, log_path, code, msg, cancel=False)
            raise _failure_error(msg, code, paths, plan, log_path, notify_fn)
        if time.monotonic() >= deadline:
            reason = str(ev.get("reason") or "pending")
            _append_log(log_path, "launcher readiness not confirmed within %.2fs (reason=%s); refusing exit and cancelling stale attempt" % (float(confirm_timeout), reason))
            _mark_attempt_terminal(paths, plan, pid, launch_token, launcher_pid, log_path,
                                   "confirmation_timeout", "update launcher did not confirm readiness before timeout",
                                   cancel=True)
            err = H.HandoffError("the update launcher did not confirm readiness before timeout; installer will not be started",
                                 "launcher_not_ready", detail="%s (%s)" % (paths["state"], reason))
            err.state_path = str(paths["state"])
            err.inspection = {"state": "ended", "code": "ended_confirmation_timeout", "reason": reason}
            raise err
        time.sleep(0.05)


def check_handoff_readiness(launch_info, *, plan, pid):
    """ZH: 异步确认查询（供发起窗口轮询）：不修改任何文件，返回 ready/pending/failed/cancelled/exited/invalid 及原因。 EN: Poll helper for the initiating window: read-only decision ready/pending/failed/cancelled/exited/invalid with reasons."""
    paths = _handoff_paths_from_launch_info(launch_info)
    if paths is None:
        return {"decision": "invalid", "reason": "missing_handoff_paths", "status": "", "code": "", "message": "",
                "proc_alive": None, "launch_token": "", "launcher_pid": None}
    try:
        ev = _evaluate_launch_readiness(paths, proc=None, plan=plan, pid=int(pid),
                                        launch_token=str(launch_info.get("launch_token") or ""),
                                        launcher_pid=launch_info.get("launcher_pid"),
                                        log_path=launch_info.get("log_path"))
    except Exception as exc:
        return {"decision": "pending", "reason": "readiness_check_error:" + type(exc).__name__,
                "status": "", "code": "", "message": str(exc), "proc_alive": None,
                "launch_token": str(launch_info.get("launch_token") or ""),
                "launcher_pid": launch_info.get("launcher_pid")}
    keys = ("decision", "reason", "status", "code", "message", "exit_code", "proc_alive", "ownership_probe",
            "state_ready", "attribution_ready", "lock_match", "config_match", "state_token_match",
            "state_identity_match", "state_launcher_match", "installer_match", "launch_token",
            "launcher_pid", "original_pid", "identity", "state_path", "log_path",
            "lock_read", "state_read", "cancel_signal_present", "cancel_signal_valid", "cancel_ack_valid",
            "cancel_ack_present", "installer_started_ready")
    out = {k: ev.get(k) for k in keys}
    st = ev.get("state") or {}
    out["state_summary"] = {k: st.get(k) for k in ("schema", "kind", "identity", "status", "code", "message",
                                               "original_pid", "launcher_pid", "monitor_pid", "installer_pid",
                                               "launch_token", "updated_utc") if k in st}
    return out


def mark_handoff_ready(launch_info, *, plan=None, pid=None):
    """ZH: 在可信就绪后仅把同 token 的 lock 标记为 confirmed（不覆盖状态/不清锁）。 EN: Mark only the same-token lock as confirmed after trusted readiness; never overwrites state or clears locks."""
    paths = _handoff_paths_from_launch_info(launch_info)
    if paths is None:
        return {"ok": False, "code": "missing_paths"}
    token = str(launch_info.get("launch_token") or "")
    launcher_pid = launch_info.get("launcher_pid")
    identity = str((plan or {}).get("identity") or launch_info.get("identity") or "")
    expected_original = int(pid if pid is not None else (launch_info.get("original_pid") or 0))
    sig = _cancel_signal_info(paths, token, identity=identity, original_pid=expected_original, launcher_pid=launcher_pid)
    if sig.get("present"):
        return {"ok": False, "code": "cancel_marker", "state_path": str(paths["state"])}
    lock_st, lock_doc, _ = _inspect_read_json(paths["lock"])
    if lock_st == "ok" and isinstance(lock_doc, dict):
        if str(lock_doc.get("launch_token") or "") == token and str(lock_doc.get("cancel_token") or "") == token:
            return {"ok": False, "code": "cancel_marker", "state_path": str(paths["state"])}
    ok = _mark_lock_fields(paths, token, launcher_pid, attempts=3, delay=0.015, stage="confirmed",
                           confirmation="confirmed", confirmed_utc=_utc_now_text())
    return {"ok": bool(ok), "code": "" if ok else "write_failed", "state_path": str(paths["state"])}


def mark_handoff_failed(launch_info, *, code="launcher_failed", message="", plan, pid):
    """ZH: 异步确认发现失败/退出时，仅对本代 token 写入 failed 状态（供下次安全重试归档），不删锁。 EN: On async failure/exit, write a failed state only for this generation so a later retry can archive safely; never deletes locks."""
    paths = _handoff_paths_from_launch_info(launch_info)
    if paths is None:
        return {"ok": False, "code": "missing_paths"}
    ok = _mark_attempt_terminal(paths, plan, int(pid), str(launch_info.get("launch_token") or ""),
                                launch_info.get("launcher_pid"), launch_info.get("log_path"),
                                str(code or "launcher_failed"), str(message or "update launcher failed"),
                                cancel=False, fast=True)
    return {"ok": bool(ok), "code": "" if ok else "write_failed"}


def cancel_pending_handoff(launch_info, *, reason="user_cancel", plan=None, pid=None):
    """ZH: 非阻塞撤回请求（供 UI 与直接 API）：先写每次交接独立的取消信号（不依赖可能被只读占用的 lock/state），再短重试写 cancelled 状态与 lock cancel_token；随后只读核对一次启动器确认。ok 只表示“撤回请求已可靠持久化（信号/lock 标记）”，confirmed 才表示启动器确认且已退出、无安装器启动；安装器已启动返回 already_started，绝不声称已停止。 EN: Non-blocking withdrawal request (UI and direct API): write the per-attempt cancellation signal first (independent of a possibly read-only lock/state), then short-bounded writes of cancelled state and lock cancel_token, and perform one read-only confirmation check. ok only means the request was reliably persisted (signal/lock marker); confirmed means the launcher acknowledged, exited and no installer started; if the installer already started return already_started and never claim it was stopped."""
    paths = _handoff_paths_from_launch_info(launch_info)
    if paths is None:
        return {"ok": False, "requested": False, "confirmed": False, "code": "missing_paths",
                "status": "cancel_unconfirmed", "started": False}
    token = str(launch_info.get("launch_token") or "")
    launcher_pid = launch_info.get("launcher_pid")
    expected_original = int(pid if pid is not None else (launch_info.get("original_pid") or 0))
    res = _apply_cancel_request(paths, plan, expected_original, token, launcher_pid,
                                launch_info.get("log_path"), str(reason or "user_cancel"))
    if res.get("already_started"):
        return {"ok": False, "requested": False, "confirmed": False, "code": "already_started",
                "status": "installer_started", "started": True, "state": "installer_started",
                "writes": res, "state_path": str(paths["state"]),
                "cancel_signal_path": str(_cancel_signal_path(paths, token) or ""),
                "cancel_ack_path": str(_cancel_ack_path(paths, token) or "")}
    confirm = check_cancel_confirmation(launch_info, plan=plan, pid=expected_original)
    if confirm.get("started"):
        return {"ok": False, "requested": False, "confirmed": False, "code": "already_started",
                "status": "installer_started", "started": True, "state": "installer_started",
                "writes": res, "confirmation": confirm, "state_path": str(paths["state"]),
                "cancel_signal_path": str(_cancel_signal_path(paths, token) or ""),
                "cancel_ack_path": str(_cancel_ack_path(paths, token) or "")}
    confirmed = bool(confirm.get("confirmed"))
    requested = bool(res.get("requested") or confirmed)
    code = "" if requested else "cancel_not_delivered"
    status = "cancelled" if confirmed else ("cancel_requested" if requested else "cancel_unconfirmed")
    return {"ok": bool(requested), "requested": requested, "confirmed": confirmed,
            "code": code, "status": status, "state": status, "started": False,
            "ownership_changed": bool(res.get("ownership_changed")),
            "signal_written": bool(res.get("signal_written")), "lock_written": bool(res.get("lock_written")),
            "state_written": bool(res.get("state_written")),
            "writes": res, "confirmation": confirm, "state_path": str(paths["state"]),
            "lock_path": str(paths["lock"]), "state_status": confirm.get("state_status", ""),
            "launcher_alive": confirm.get("launcher_alive"),
            "cancel_signal_path": str(_cancel_signal_path(paths, token) or ""),
            "cancel_ack_path": str(_cancel_ack_path(paths, token) or "")}


def _pending_launch_result(plan, paths, *, pid, launch_token, launcher_pid, state, lock, cache_resolved,
                           installer, app_current, mutex_name, log_path, confirmation_timeout,
                           outcome="confirming", started=False, exit_allowed=False):
    st = dict(state) if isinstance(state, dict) else {}
    lk = dict(lock) if isinstance(lock, dict) else {}
    status = str(st.get("status") or "starting")
    return {
        "ok": True, "started": bool(started), "duplicate": False,
        "outcome": str(outcome or "confirming"), "exit_allowed": bool(exit_allowed),
        "confirmed_started": bool(started and exit_allowed),
        "pending_confirmation": not bool(started and exit_allowed),
        "confirmation": str(lk.get("confirmation") or "pending"),
        "confirmation_timeout_seconds": round(float(confirmation_timeout or 0.0), 3),
        "identity": plan["identity"], "installer_path": str(installer), "filename": plan["filename"],
        "version": plan.get("version", ""), "current_version": plan.get("current_version", ""),
        "original_pid": int(pid),
        "launcher_pid": st.get("launcher_pid") or lk.get("launcher_pid") or launcher_pid,
        "installer_pid": st.get("installer_pid"), "status": status,
        "script_path": str(paths["script"]), "config_path": str(paths["config"]),
        "state_path": str(paths["state"]), "lock_path": str(paths["lock"]),
        "log_path": str(log_path), "recovery_path": str(installer),
        "cache_dir": str(cache_resolved), "app_dir": app_current,
        "mutex_name": mutex_name, "launch_token": str(launch_token or ""),
        "handoff_root": str(paths["root"]),
        "cancel_path": str(_cancel_signal_path(paths, launch_token) or ""),
        "cancel_ack_path": str(_cancel_ack_path(paths, launch_token) or ""),
    }

def launch_update_handoff(plan_or_paths, *, pid=None, cache_dir, log_path=None, spawn=None, timeout=45,
                          state_dir=None, notify=None, confirm_timeout=None, app_dir=None, now=None,
                          mutex_probe=None, wait_tick=None, defer_confirmation=False) -> dict:
    """ZH: 唯一交接入口：复核 plan/路径/大小/SHA 后，先取 OS 命名互斥（跨线程/跨实例原子互斥），再只读检查旧记录；确认结束的旧记录按所有者归档，活动同计划复用进度，活动异计划/判断不明/外实例保留保护并给出稳定错误码；随后生成固定脚本/参数、启动独立安装监视器。EN: Single handoff entry: re-verify plan/path/size/SHA, take the OS named mutex (atomic across threads/instances), then inspect the old record read-only; archive confirmed-ended owned records, reuse active same-plan progress, preserve protection for active other-plan/uncertain/foreign records with stable error codes, then write the fixed script/args and start the independent installer monitor."""
    plan = H.validate_install_plan(plan_or_paths)
    pid = os.getpid() if pid is None else pid
    H._need(type(pid) is int and pid > 0, "pid must be a positive process id", "bad_pid")
    H._need(sys.platform == "win32", "update handoff launcher is only supported on Windows", "launcher_unsupported")
    try:
        timeout_f = float(timeout)
    except Exception:
        timeout_f = -1.0
    H._need(0.0 < timeout_f <= 3600.0, "timeout must be between 0 and 3600 seconds", "bad_timeout")
    H._need(cache_dir is not None and str(cache_dir) != "", "cache_dir is required", "no_cache_dir")
    cache_resolved = H._resolve_cache_dir(None, cache_dir)
    H._need(H.dirs_equal(plan.get("cache_dir"), cache_resolved), "cache_dir does not match the verified plan", "cache_dir_changed")
    installer = H.check_installer_file(plan["installer_path"], cache_resolved, filename=plan["filename"],
                                      bytes_=plan["bytes"], sha256=plan["asset_sha256"])
    paths = handoff_paths(cache_resolved, state_dir)
    root = paths["root"]
    root.mkdir(parents=True, exist_ok=True)
    lp = Path(os.path.abspath(os.fspath(log_path))).resolve() if log_path else paths["log"]
    lp.parent.mkdir(parents=True, exist_ok=True)
    notify_fn = notify if notify is not None else (_show_error_message if spawn is None else None)
    app_current = H.canonical_app_dir(H.default_target_app_dir() if app_dir is None else app_dir)
    guard_handle = None
    guard_acquired = False
    with _LAUNCH_LOCK:
        try:
            baseline = _publication_baseline(paths)
            waited_on_peer = False
            wait_started = time.monotonic()
            gate_deadline = wait_started + HANDOFF_GATE_WAIT_SECONDS
            # ZH: 先抢占 OS 命名互斥；若另一实例/监视器仍持有，先辨别其是否仍在发布（锁已写但 args/state 未完成、状态已写未启动、上一代终态尚在），有界轮询一致快照；绝不把瞬时发布当损坏提前报错，也不清锁或覆盖。 EN: Acquire the OS named mutex first; while another instance/monitor holds it, distinguish an in-progress publication (lock written before args/state, state written before spawn, previous-generation terminal residue still present) and poll a consistent snapshot within the bounded gate window; never report transient publication as corruption, clear locks or overwrite.
            while True:
                handle, created, err, denied = _create_named_mutex(_handoff_mutex_name(paths))
                if handle and created:
                    guard_handle, guard_acquired = handle, True
                    break
                if handle:
                    _close_named_mutex(handle)
                if denied:
                    errd = H.HandoffError("cannot open the update handoff mutex; access denied", "handoff_access_denied", detail=str(paths["state"]))
                    errd.state_path = str(paths["state"])
                    raise errd
                waited_on_peer = True
                snap = _peer_publication_snapshot(paths, plan=plan, app_dir=app_current, timeout=timeout_f,
                                                  now=now, baseline=baseline, mutex_probe=mutex_probe)
                insp = snap["with_mutex"]
                if snap["active_same"]:
                    if snap["confirmed"]:
                        waited = time.monotonic() - wait_started
                        _append_log(lp, "duplicate launch request reuses concurrent handoff after %.3fs for identity %s" % (waited, plan["identity"]))
                        return _duplicate_result(plan, paths, snap["state"], lock=snap["lock"], inspection=insp,
                                                 outcome="reused", waited_seconds=waited)
                    # ZH: 同计划状态已写或 spawn 已返回但尚未确认启动：继续有界等待发布方确认/失败；期间绝不当作本窗口已启动。 EN: Same-plan state exists or spawn returned but launch is not yet confirmed: keep waiting within the bounded window for the publisher to confirm or fail; never treat it as this window's own start.
                elif snap["active_other"]:
                    errb = H.HandoffError("another update handoff is already in progress; wait for it or close the running installer",
                                          "handoff_in_progress", detail="%s (%s)" % (paths["state"], insp.get("code") or snap["base"].get("code") or ""))
                    errb.inspection = insp if insp.get("state") == "active" else snap["base"]
                    errb.state_path = str(paths["state"])
                    raise errb
                elif snap["foreign"]:
                    errf = H.HandoffError("an existing update handoff belongs to another application instance or directory; it is preserved",
                                          "handoff_foreign", detail=str(paths["state"]))
                    errf.inspection = snap["base"]
                    errf.state_path = str(paths["state"])
                    raise errf
                elif (snap["failed"] or snap["cancelled"] or snap["finished"]) and snap["peer_changed"]:
                    # ZH: 同一计划等待方观察到并发尝试已进入终态：明确报失败，不把它当作复用成功，也不自动替它再启动一次。 EN: Same-plan waiter observed the concurrent attempt reach a terminal state: report explicit failure, never reuse success or auto-retry it.
                    raise _previous_handoff_failed_error(paths, snap, "concurrent handoff ended: " + (snap["status"] or snap["base"].get("code") or ""))
                # 其它情况（锁已写未发布/state 缺失/旧代终态未变/读共享冲突/旧 active 尚在）继续等待到有界期限。
                if time.monotonic() >= gate_deadline:
                    if snap["active_same"]:
                        waited = time.monotonic() - wait_started
                        _append_log(lp, "concurrent handoff still preparing; returning non-exit preparing result for identity %s" % plan["identity"])
                        return _duplicate_result(plan, paths, snap["state"], lock=snap["lock"], inspection=insp,
                                                 outcome="preparing", waited_seconds=waited)
                    if snap["active_other"]:
                        errb = H.HandoffError("another update handoff is already in progress; wait for it or close the running installer",
                                              "handoff_in_progress", detail="%s (%s)" % (paths["state"], insp.get("code") or snap["base"].get("code") or ""))
                        errb.inspection = insp if insp.get("state") == "active" else snap["base"]
                        errb.state_path = str(paths["state"])
                        raise errb
                    if snap["foreign"]:
                        errf = H.HandoffError("an existing update handoff belongs to another application instance or directory; it is preserved",
                                              "handoff_foreign", detail=str(paths["state"]))
                        errf.inspection = snap["base"]
                        errf.state_path = str(paths["state"])
                        raise errf
                    if (snap["failed"] or snap["cancelled"] or snap["finished"]) and snap["peer_changed"]:
                        raise _previous_handoff_failed_error(paths, snap, "concurrent handoff ended: " + (snap["status"] or snap["base"].get("code") or ""))
                    # ZH: 有界期限后仍无法核实发布结果：保持保护并交给重新检测/详情，不成功、不清锁、不抢占。 EN: Publication still cannot be verified after the bounded window: keep protection and defer to Re-check/Details; no success, no clearing, no preemption.
                    insp_err = snap["base"] if snap["base"].get("state") == "uncertain" else insp
                    if insp_err.get("state") == "ended":
                        insp_err = dict(insp_err)
                        insp_err["concurrent_mutex_held"] = True
                    erru = H.HandoffError("the concurrent update handoff could not be verified within the bounded publication window; re-check or view details before retrying",
                                          "handoff_uncertain", detail="%s (%s): %s" % (paths["state"], insp_err.get("code") or snap["base"].get("code") or "", insp_err.get("detail") or ""))
                    erru.inspection = insp_err
                    erru.state_path = str(paths["state"])
                    raise erru
                # ZH: 有界等待期间允许调用方（如 GUI）泵事件以保持重绘/计时器响应；等待方仍不重入或抢占。 EN: Let a caller (e.g. GUI) pump events during the bounded wait so repaint/timers stay responsive; the waiter still neither re-enters nor preempts.
                if callable(wait_tick):
                    try:
                        wait_tick()
                    except Exception:
                        pass
                time.sleep(0.025)
            if not guard_acquired:
                errg = H.HandoffError("could not acquire the update handoff mutex", "handoff_mutex_unavailable",
                                      detail=str(paths["state"]))
                errg.state_path = str(paths["state"])
                raise errg
            wait_elapsed = (time.monotonic() - wait_started) if waited_on_peer else 0.0
            if waited_on_peer:
                # ZH: 等待方拿到互斥后重新核对最终记录：同计划仅复用已启动任务或明确失败；不同计划在确认前一方结束且互斥释放后可按正常所有者规则处理。 EN: After acquiring the guard, a waiter rechecks the final record: same-plan only reuses an already launched task or gets an explicit failure; a different plan may proceed through normal owner rules only after the earlier holder ended and released the mutex.
                final = _peer_publication_snapshot(paths, plan=plan, app_dir=app_current, timeout=timeout_f,
                                                   now=now, baseline=baseline, mutex_probe=lambda _name: False)
                insp_final = final["with_mutex"]
                if final["active_same"] and final["launched"] and not final["preparing"]:
                    _append_log(lp, "duplicate launch request reuses completed publication after %.3fs for identity %s" % (wait_elapsed, plan["identity"]))
                    return _duplicate_result(plan, paths, final["state"], lock=final["lock"], inspection=insp_final,
                                             outcome="reused", waited_seconds=wait_elapsed)
                if final["active_same"] and final.get("confirmation_pending") and not final["confirmed"]:
                    # ZH: 第一方已启动监视器但仍在等待可信就绪确认：第二方只得到非退出 preparing，不抢占、不双启动。 EN: The first party spawned its monitor but is still awaiting trusted readiness; the second party gets non-exit preparing only, never pre-empts or spawns twice.
                    return _duplicate_result(plan, paths, final["state"], lock=final["lock"], inspection=insp_final,
                                             outcome="preparing", waited_seconds=wait_elapsed)
                if final["active_same"] and final.get("peer_changed"):
                    raise _previous_handoff_failed_error(paths, final, "concurrent handoff released before launching")
                if final["active_other"]:
                    errb = H.HandoffError("another update handoff is already in progress; wait for it or close the running installer",
                                          "handoff_in_progress", detail="%s (%s)" % (paths["state"], insp_final.get("code") or final["base"].get("code") or ""))
                    errb.inspection = insp_final
                    errb.state_path = str(paths["state"])
                    raise errb
                if final["foreign"]:
                    errf = H.HandoffError("an existing update handoff belongs to another application instance or directory; it is preserved",
                                          "handoff_foreign", detail=str(paths["state"]))
                    errf.inspection = final["base"]
                    errf.state_path = str(paths["state"])
                    raise errf
                if final["uncertain"] or final.get("mutex_verification_uncertain"):
                    erru = H.HandoffError("the concurrent update handoff could not be verified after the mutex was released; re-check or view details before retrying",
                                          "handoff_uncertain", detail="%s (%s): %s" % (paths["state"], insp_final.get("code") or "", insp_final.get("detail") or ""))
                    erru.inspection = insp_final
                    erru.state_path = str(paths["state"])
                    raise erru
                if final.get("peer_changed"):
                    # ZH: 等待期间确实出现了新的记录/发布变化却未能形成可复用任务或明确终态：明确失败，不自动替它启动。 EN: A new record/publication change did appear during the wait but did not yield a reusable task or clear terminal state: explicit failure; never auto-start for it.
                    raise _previous_handoff_failed_error(paths, final, "concurrent handoff released without a reusable active task")
                # ZH: 等待期间未观察到任何记录变化（例如上一代监视器在记录被显式重置/清理后释放互斥、或对方在写入任何记录前退出）：不存在需要归责的并发发布，落到正常所有者获取与检查流程；若现行记录仍是活动同计划，仍只会复用/准备，不抢占。 EN: No record change was observed during the wait (e.g. a previous-generation monitor releasing the mutex after records were explicitly reset/cleared, or a peer exiting before writing any record): there is no concurrent publication to blame; fall through to normal owner acquisition/inspection. If the current record is still an active same-plan handoff, it still yields only reuse/preparing and never preempts.
            # The newly created guard mutex is ours; only a pre-existing handle would mean another monitor, and that case was handled above before acquisition.
            mode, existing = _acquire_launch_lock(paths, plan, pid, timeout_f, app_dir=app_current, now=now,
                                                   mutex_probe=(lambda _name: False) if guard_acquired else mutex_probe)
            if mode == "duplicate":
                lock, state = existing
                _append_log(lp, "duplicate launch request ignored; handoff already active for identity " + plan["identity"])
                return _duplicate_result(plan, paths, state, lock=lock)
            lock_doc = existing if isinstance(existing, dict) else (_read_json_stable(paths["lock"]) or {})
            launch_token = str(lock_doc.get("launch_token") or "")
            mutex_name = str(lock_doc.get("mutex_name") or _handoff_mutex_name(paths))
            try:
                # ZH: 每次启动都重写固定脚本与 JSON 参数文件，避免被替换；脚本为 UTF-8 BOM 以兼容 Windows PowerShell 5.1 的中文提示。
                # EN: Rewrite the fixed script and JSON args on every launch to prevent tampering; the script is UTF-8 with BOM so Windows PowerShell 5.1 parses the Chinese prompts.
                _atomic_write_text(paths["script"], PS_SCRIPT_TEMPLATE, encoding="utf-8-sig")
                create_utc = _process_create_time_utc(pid)
                config = {
                    "schema": LAUNCHER_SCHEMA,
                    "kind": LAUNCHER_KIND,
                    "mode": LAUNCH_MODE,
                    "identity": plan["identity"],
                    "installer_path": str(installer),
                    "filename": plan["filename"],
                    "version": plan.get("version", ""),
                    "current_version": plan.get("current_version", ""),
                    "channel": plan.get("channel", ""),
                    "source": plan.get("source", ""),
                    "expected_sha256": plan["asset_sha256"],
                    "expected_bytes": int(plan["bytes"]),
                    "cache_dir": str(cache_resolved),
                    "install_form": plan["install_form"],
                    "format": plan["format"],
                    "original_pid": int(pid),
                    "original_create_time_utc": create_utc,
                    "timeout_seconds": timeout_f,
                    "log_path": str(lp),
                    "state_path": str(paths["state"]),
                    "lock_path": str(paths["lock"]),
                    "script_path": str(paths["script"]),
                    "handoff_root": str(root),
                    "cancel_path": str(_cancel_signal_path(paths, launch_token) or ""),
                    "cancel_ack_path": str(_cancel_ack_path(paths, launch_token) or ""),
                    "app_dir": app_current,
                    "target_app_dir": app_current,
                    "launch_token": launch_token,
                    "mutex_name": mutex_name,
                    # ZH: 只有生产默认路径（未注入 spawn/notify）才由脚本弹可见提示；测试注入 notify 时关闭脚本弹窗，避免阻塞。
                    # EN: Only the production default path (no injected spawn/notify) shows the script prompt; injecting notify disables the script popup so tests never block.
                    "interactive_prompt": bool(notify is None and spawn is None),
                }
                _atomic_write_json(paths["config"], config)
                _atomic_write_json(paths["state"], _initial_state(
                    plan, int(pid), lp, launch_token=launch_token, mutex_name=mutex_name,
                    app_dir=app_current, target_app_dir=app_current, handoff_root=str(root)))
                # ZH: 状态发布完成，更新锁阶段；即使此更新失败，state 已带同 token，等待方可辨别已发布待启动。 EN: State publication complete; advance lock stage. Even if this write fails, state already carries the same token so waiters can identify a published but not-yet-launched attempt.
                try:
                    lock_doc = _read_json_stable(paths["lock"]) or lock_doc
                    lock_doc["stage"] = "prepared"
                    _atomic_write_json(paths["lock"], lock_doc)
                except Exception:
                    pass
                if confirm_timeout is None:
                    confirm = CONFIRM_TIMEOUT_SECONDS if spawn is None else 0.0
                else:
                    confirm = max(0.0, float(confirm_timeout))
                defer_readiness = bool(defer_confirmation and spawn is None)
                legacy_confirm = bool(spawn is not None and confirm <= 0)
                argv = [_ps_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                        "-File", str(paths["script"]), "-ConfigPath", str(paths["config"])]
                try:
                    if spawn is None:
                        proc = _default_spawn(argv, cwd=str(root))
                    else:
                        proc = spawn(argv)
                except Exception as exc:
                    msg = "launcher spawn failed: " + str(exc)
                    err_state = _initial_state(plan, int(pid), lp, launch_token=launch_token, mutex_name=mutex_name,
                                               app_dir=app_current, target_app_dir=app_current, handoff_root=str(root))
                    err_state.update({"status": "failed", "code": "launcher_spawn_failed", "message": msg, "updated_utc": _utc_now_text()})
                    try:
                        _atomic_write_json(paths["state"], err_state)
                    except Exception:
                        pass
                    raise _failure_error(msg, "launcher_spawn_failed", paths, plan, lp, notify_fn) from exc
                launcher_pid = _proc_pid(proc)
                lock_doc = _read_json_stable(paths["lock"]) or lock_doc
                lock_doc["launcher_pid"] = launcher_pid
                lock_doc["stage"] = "launched"
                lock_doc["confirmation"] = "legacy" if legacy_confirm else "pending"
                if type(launcher_pid) is int and launcher_pid > 0:
                    lp_probe = _probe_process(launcher_pid)
                    if lp_probe.get("create_time_utc"):
                        lock_doc["launcher_create_time_utc"] = lp_probe["create_time_utc"]
                    if lp_probe.get("exe"):
                        lock_doc["launcher_exe"] = lp_probe["exe"]
                lock_written = False
                try:
                    _atomic_write_json(paths["lock"], lock_doc)
                    lock_written = True
                except Exception:
                    lock_written = False
                _append_log(lp, "launcher spawned; launcher_pid=%s; argv=%r" % (launcher_pid, argv))
                if defer_readiness:
                    # ZH: 默认真实启动路径只返回待确认结果；mainwindow 以 QTimer 异步核对同 token 的 waiting，未确认前绝不授权退出。 EN: The default real spawn path returns a pending-confirmation result only; mainwindow polls same-token waiting asynchronously and never authorises exit before confirmation.
                    if not lock_written:
                        try:
                            _mark_attempt_terminal(paths, plan, int(pid), launch_token, launcher_pid, lp,
                                                   "launcher_failed", "could not publish launcher ownership before confirmation", cancel=True)
                        except Exception:
                            pass
                        erru = H.HandoffError("could not publish launcher ownership before readiness confirmation", "launcher_failed", detail=str(paths["lock"]))
                        erru.state_path = str(paths["state"])
                        raise erru
                    _append_log(lp, "awaiting launcher readiness confirmation (deferred); launcher_pid=%s" % launcher_pid)
                    return _pending_launch_result(plan, paths, pid=pid, launch_token=launch_token, launcher_pid=launcher_pid,
                                                  state=None, lock=lock_doc, cache_resolved=cache_resolved,
                                                  installer=installer, app_current=app_current, mutex_name=mutex_name,
                                                  log_path=lp, confirmation_timeout=confirm, outcome="confirming",
                                                  started=False, exit_allowed=False)
                state = _confirm_launcher_started(paths, proc, confirm, plan, int(pid), lp, notify_fn) if confirm > 0 else None
                if isinstance(state, dict) and str(state.get("status") or "") in LAUNCHER_READY_STATUSES:
                    _mark_lock_fields(paths, launch_token, launcher_pid, stage="confirmed", confirmation="confirmed",
                                      confirmed_utc=_utc_now_text())
                    lock_doc["stage"] = "confirmed"
                    lock_doc["confirmation"] = "confirmed"
                if state is None:
                    state = _initial_state(plan, int(pid), lp, launcher_pid, launch_token=launch_token,
                                           mutex_name=mutex_name, app_dir=app_current,
                                           target_app_dir=app_current, handoff_root=str(root))
                if spawn is None and guard_handle:
                    # ZH: 真实监视器已打开同名互斥并写入状态；此时交还 Python 句柄，由监视器持续持有到安装器进程树结束。 EN: The real monitor has opened the same mutex and written state; hand over the Python handle so the monitor holds it until the installer process tree ends.
                    _close_named_mutex(guard_handle)
                    guard_handle = None
                return {
                    "ok": True,
                    "started": True,
                    "duplicate": False,
                    # ZH: 显式标记本次窗口成功交接并获准退出一次；与 duplicate 的 exit_allowed=False 对称。 EN: Explicitly marks a handoff started by this window that may exit once; mirrors duplicate's exit_allowed=False.
                    "outcome": "started",
                    "exit_allowed": True,
                    "confirmed_started": True,
                    "pending_confirmation": False,
                    "confirmation": str(lock_doc.get("confirmation") or "legacy"),
                    "identity": plan["identity"],
                    "installer_path": str(installer),
                    "filename": plan["filename"],
                    "version": plan.get("version", ""),
                    "original_pid": int(pid),
                    "launcher_pid": state.get("launcher_pid") or launcher_pid,
                    "installer_pid": state.get("installer_pid"),
                    "status": state.get("status", "starting") if isinstance(state, dict) else "starting",
                    "script_path": str(paths["script"]),
                    "config_path": str(paths["config"]),
                    "state_path": str(paths["state"]),
                    "lock_path": str(paths["lock"]),
                    "log_path": str(lp),
                    "recovery_path": str(installer),
                    "cache_dir": str(cache_resolved),
                    "app_dir": app_current,
                    "mutex_name": mutex_name,
                    "launch_token": launch_token,
                    "handoff_root": str(root),
                }
            except H.HandoffError:
                raise
            except Exception as exc:
                msg = "unexpected launcher failure: " + str(exc)
                # ZH: 发布阶段异常时尽力写入带同一 token 的 failed 状态，等待方得到明确失败而不是把残留当损坏。 EN: On unexpected publication failure, best-effort write a failed state with the same token so waiters receive an explicit failure instead of treating residue as corruption.
                try:
                    cur_lock = _read_json_stable(paths["lock"]) or {}
                    if str(cur_lock.get("launch_token") or "") == launch_token:
                        st = _initial_state(plan, int(pid), lp, launch_token=launch_token, mutex_name=mutex_name,
                                            app_dir=app_current, target_app_dir=app_current, handoff_root=str(root))
                        st.update({"status": "failed", "code": "launcher_failed", "message": msg, "updated_utc": _utc_now_text()})
                        _atomic_write_json(paths["state"], st)
                except Exception:
                    pass
                err = _failure_error(msg, "launcher_failed", paths, plan, lp, notify_fn)
                raise err from exc
        finally:
            if guard_handle:
                _close_named_mutex(guard_handle)
                guard_handle = None

