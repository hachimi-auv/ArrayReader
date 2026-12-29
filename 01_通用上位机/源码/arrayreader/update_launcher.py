"""ZH: 独立于安装目录的本机更新启动器：在用户数据目录生成固定 PowerShell 脚本与 JSON 参数列表（禁止 shell 字符串拼接/任意链接/目录扫描），等待原 PID 真正退出后以交互方式（无任何静默参数）仅启动一次已核验安装器；失败写日志、状态与可见提示并给出恢复路径。
EN: Local update launcher independent of the install directory: writes a fixed PowerShell script and JSON argument file in the user data directory (no shell string concatenation, arbitrary links or directory scanning), waits for the original PID to truly exit, then launches the verified installer interactively (no silent arguments) exactly once; failures write a log/state and a visible prompt with a recovery path.

ZH: PowerShell 失败时用 WScript.Shell.Popup 显示中英提示；Python 侧启动失败时用 MessageBoxW 并在异常中带 .log_path/.recovery_path。测试可注入 spawn/notify，流程不执行真实安装器。
EN: The PowerShell script shows a bilingual WScript.Shell.Popup on failure; Python-side spawn failures use MessageBoxW and attach .log_path/.recovery_path to HandoffError. Tests may inject spawn/notify and never execute a real installer.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import update_handoff as H
from .version import APP_NAME

LAUNCHER_SCHEMA = 1
LAUNCHER_KIND = "arrayreader.update.launcher"
LAUNCHER_STATE_KIND = "arrayreader.update.launcher.state"
LAUNCHER_LOCK_KIND = "arrayreader.update.launcher.lock"
LAUNCH_MODE = "interactive_no_args"
SCRIPT_NAME = "ArrayReader_UpdateHandoff.ps1"
CONFIG_NAME = "ArrayReader_UpdateHandoff.args.json"
STATE_NAME = "ArrayReader_UpdateHandoff.state.json"
LOCK_NAME = "ArrayReader_UpdateHandoff.lock"
LOG_NAME = "ArrayReader_UpdateHandoff.log"
ACTIVE_STATE_GRACE_SECONDS = 15.0
CONFIRM_TIMEOUT_SECONDS = 3.0
PS_SCRIPT_TEMPLATE = r"""# ArrayReader update handoff launcher (fixed script; every value comes from the JSON config).
# ZH: ArrayReader 更新交接启动器：固定脚本，所有参数来自 JSON 配置；不拼接命令字符串、不扫描目录、不按进程名结束进程。
param(
    [Parameter(Mandatory = $true)][string]$ConfigPath
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$script:Config = $null
$script:StatePath = ''
$script:LogPath = ''
$script:RecoveryPath = ''
$script:PromptEnabled = $true
$script:TimeoutSeconds = 45.0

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

function Save-State {
    param([string]$Status, [string]$Message = '', [int]$InstallerPid = 0, [string]$Code = '')
    $cfg = $script:Config
    $installerPidValue = $null
    if ($InstallerPid -gt 0) { $installerPidValue = $InstallerPid }
    $doc = [ordered]@{
        schema = 1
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
        original_pid = [int]$cfg.original_pid
        launcher_pid = $PID
        installer_pid = $installerPidValue
        status = $Status
        code = $Code
        message = $Message
        log_path = $script:LogPath
        recovery_path = [string]$cfg.installer_path
        updated_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
    $json = $doc | ConvertTo-Json -Depth 6 -Compress
    $tmp = $script:StatePath + '.tmp-' + $PID
    [System.IO.File]::WriteAllText($tmp, $json, (New-Object System.Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $tmp -Destination $script:StatePath -Force
}

function Fail {
    param([string]$Code, [string]$Message)
    Write-Log ('failed[{0}]: {1}' -f $Code, $Message)
    try { Save-State -Status 'failed' -Code $Code -Message $Message } catch { }
    Show-Failure ('[{0}] {1}' -f $Code, $Message)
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
    $script:LogPath = [string]$cfg.log_path
    $script:RecoveryPath = [string]$cfg.installer_path
    $script:TimeoutSeconds = [double]$cfg.timeout_seconds
    if ($cfg.PSObject.Properties.Name -contains 'interactive_prompt') { $script:PromptEnabled = [bool]$cfg.interactive_prompt }
    if ([string]::IsNullOrWhiteSpace($script:StatePath)) { throw 'state_path is missing' }
    if ([string]::IsNullOrWhiteSpace($script:LogPath)) { throw 'log_path is missing' }
    if ([string]$cfg.schema -ne '1') { throw 'unsupported config schema' }
    if ([string]$cfg.kind -ne 'arrayreader.update.launcher') { throw 'unsupported config kind' }
    if ([string]$cfg.install_form -ne 'installer') { throw 'install form is not installer' }
    if ([string]$cfg.format -ne 'exe-installer') { throw 'installer format is not exe-installer' }
    if ([string]$cfg.mode -ne 'interactive_no_args') { throw 'unsupported launch mode' }
    Write-Log ('launcher start; original_pid={0}; timeout={1}s; arguments=<empty>' -f [int]$cfg.original_pid, $script:TimeoutSeconds)
    Save-State -Status 'starting' -Message 'launcher started'
    $null = Assert-Installer -Path ([string]$cfg.installer_path) -ExpectedName ([string]$cfg.filename) -ExpectedBytes ([int64]$cfg.expected_bytes) -ExpectedSha ([string]$cfg.expected_sha256)
    Save-State -Status 'waiting' -Message 'waiting for the original process to exit'
    Write-Log ('waiting for original pid {0} to exit' -f [int]$cfg.original_pid)
    $exited = Wait-OriginalProcess -OriginalPid ([int]$cfg.original_pid) -TimeoutSeconds $script:TimeoutSeconds -ExpectedCreateUtc ([string]$cfg.original_create_time_utc)
    if (-not $exited) {
        $msg = ('ArrayReader 原进程（PID {0}）在 {1} 秒内未退出，安装器未启动。' -f [int]$cfg.original_pid, $script:TimeoutSeconds)
        Fail 'wait_timeout' $msg
        exit 2
    }
    Write-Log ('original pid {0} exited; re-verifying installer before launch' -f [int]$cfg.original_pid)
    $installer = Assert-Installer -Path ([string]$cfg.installer_path) -ExpectedName ([string]$cfg.filename) -ExpectedBytes ([int64]$cfg.expected_bytes) -ExpectedSha ([string]$cfg.expected_sha256)
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $installer
    $psi.Arguments = ''
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = [System.IO.Path]::GetDirectoryName($installer)
    $proc = [System.Diagnostics.Process]::Start($psi)
    if ($null -eq $proc -or $proc.Id -le 0) { throw 'installer process did not start' }
    Write-Log ('installer started interactively; installer_pid={0}; arguments=<empty>' -f $proc.Id)
    Save-State -Status 'installer_started' -InstallerPid $proc.Id -Message 'installer started interactively with no arguments'
    exit 0
} catch {
    $message = $_.Exception.Message
    Fail 'launcher_failed' $message
    exit 1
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


def _atomic_write_text(path, text: str, encoding: str = "utf-8"):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp-" + os.urandom(4).hex())
    try:
        # ZH: 固定脚本/JSON 以原样换行写入（newline=""），避免 Windows 文本模式把 \n 改成 \r\n 导致模板漂移。
        # EN: Write the fixed script/JSON with verbatim newlines (newline="") so Windows text mode never rewrites \n to \r\n and changes the template.
        with open(tmp, "w", encoding=encoding, newline="") as f:
            f.write(text)
        os.replace(tmp, p)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_write_json(path, doc):
    _atomic_write_text(path, json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=False) + "\n", encoding="utf-8")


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
    _append_log(log_path, "launcher failure: " + str(message))
    try:
        paths["lock"].unlink(missing_ok=True)
    except OSError:
        pass
    _notify_failure(notify_fn, plan, log_path, str(message))
    err = H.HandoffError("update launcher failed: " + str(message), code or "launcher_failed", detail=str(log_path))
    err.log_path = str(log_path)
    err.recovery_path = str(plan.get("installer_path", ""))
    err.state_path = str(paths["state"])
    return err


def _initial_state(plan: dict, pid: int, log_path, launcher_pid=None) -> dict:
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
        "original_pid": pid,
        "launcher_pid": launcher_pid,
        "installer_pid": None,
        "status": "starting",
        "code": "",
        "message": "launcher spawn pending",
        "log_path": str(log_path),
        "recovery_path": plan.get("installer_path", ""),
        "updated_utc": _utc_now_text(),
    }


def _lock_active(paths, timeout: float) -> bool:
    lock = H._read_json(paths["lock"])
    state = H._read_json(paths["state"])
    if not isinstance(lock, dict) and not isinstance(state, dict):
        return False
    status = str((state or {}).get("status") or "")
    if status == "failed":
        return False
    # ZH: 安装器一旦启动，同一交接不再重复启动（即使安装器进程很快退出）。 EN: Once the installer started, this handoff never launches it a second time (even if the installer exits quickly).
    if status == "installer_started":
        return True
    for candidate in ((lock or {}).get("launcher_pid"), (state or {}).get("launcher_pid"), (state or {}).get("installer_pid")):
        if type(candidate) is int and _pid_alive(candidate):
            return True
    # ZH: 自定义 spawn 替身可能不带真实 PID：状态/锁刚写入的宽限期内仍视为进行中，避免重复点击二次启动。 EN: An injected spawn stand-in may have no real PID; a freshly written lock/state stays active during the grace window so double clicks never launch twice.
    try:
        mtimes = [p.stat().st_mtime for p in (paths["lock"], paths["state"]) if p.exists()]
    except OSError:
        mtimes = []
    if not mtimes:
        return False
    grace = max(ACTIVE_STATE_GRACE_SECONDS, float(timeout) + ACTIVE_STATE_GRACE_SECONDS)
    return (time.time() - max(mtimes)) < grace


def _acquire_launch_lock(paths, plan: dict, pid: int, timeout: float):
    # ZH: 返回 ("started", None) 或 ("duplicate", (lock, state))；不同计划且已有交接进行中抛 handoff_in_progress。
    # EN: Return ("started", None) or ("duplicate", (lock, state)); a different plan while a handoff is active raises handoff_in_progress.
    if _lock_active(paths, timeout):
        lock = H._read_json(paths["lock"]) or {}
        state = H._read_json(paths["state"]) or {}
        existing_identity = str(lock.get("identity") or state.get("identity") or "")
        if existing_identity and existing_identity == plan["identity"]:
            return ("duplicate", (lock, state))
        raise H.HandoffError("another update handoff is already in progress; wait for it or close the running installer",
                             "handoff_in_progress", detail=str(paths["state"]))
    for key in ("lock", "state", "config"):
        try:
            paths[key].unlink(missing_ok=True)
        except OSError:
            pass
    lock_doc = {
        "schema": LAUNCHER_SCHEMA,
        "kind": LAUNCHER_LOCK_KIND,
        "identity": plan["identity"],
        "original_pid": pid,
        "launcher_pid": None,
        "timeout_seconds": float(timeout),
        "created_utc": _utc_now_text(),
        "script_path": str(paths["script"]),
        "config_path": str(paths["config"]),
        "state_path": str(paths["state"]),
        "log_path": str(paths["log"]),
    }
    try:
        _atomic_write_json(paths["lock"], lock_doc)
    except Exception as exc:
        raise H.HandoffError("could not create the update handoff lock: %s" % (exc,), "launcher_lock_failed") from exc
    return ("started", None)


def _duplicate_result(plan: dict, paths, state: dict) -> dict:
    state = state if isinstance(state, dict) else {}
    log_path = state.get("log_path") or str(paths["log"])
    return {
        "ok": True,
        "started": False,
        "duplicate": True,
        "already_started": True,
        "identity": plan["identity"],
        "installer_path": plan["installer_path"],
        "filename": plan["filename"],
        "version": plan.get("version", ""),
        "original_pid": state.get("original_pid"),
        "launcher_pid": state.get("launcher_pid"),
        "installer_pid": state.get("installer_pid"),
        "status": state.get("status", ""),
        "script_path": str(paths["script"]),
        "config_path": str(paths["config"]),
        "state_path": str(paths["state"]),
        "log_path": str(log_path),
        "recovery_path": plan["installer_path"],
    }


def _confirm_launcher_started(paths, proc, confirm_timeout: float, plan: dict, pid: int, log_path, notify_fn):
    # ZH: 真实启动后短暂观察状态文件：脚本进入 waiting/installer_started 才算成功；failed/提前退出则报错并保留日志/恢复路径。
    # EN: After a real spawn, watch the state file briefly: success only once the script reports waiting/installer_started; failed/early exit raises with log/recovery paths.
    if confirm_timeout <= 0:
        return None
    deadline = time.monotonic() + float(confirm_timeout)
    while True:
        state = H._read_json(paths["state"]) or {}
        status = str(state.get("status") or "")
        if status in ("waiting", "installer_started"):
            return state
        if status == "failed":
            message = str(state.get("message") or state.get("code") or "update launcher failed")
            code = str(state.get("code") or "launcher_failed")
            raise _failure_error(message, code, paths, plan, log_path, notify_fn)
        exited = _proc_poll(proc)
        if exited is not None:
            state = H._read_json(paths["state"]) or {}
            status = str(state.get("status") or "")
            if status in ("waiting", "installer_started"):
                return state
            if status == "failed":
                message = str(state.get("message") or state.get("code") or "update launcher failed")
                code = str(state.get("code") or "launcher_failed")
                raise _failure_error(message, code, paths, plan, log_path, notify_fn)
            raise _failure_error("update launcher exited before waiting for ArrayReader (exit=%s)" % exited,
                                 "launcher_failed", paths, plan, log_path, notify_fn)
        if time.monotonic() >= deadline:
            _append_log(log_path, "launcher confirmation window elapsed; launcher process still running")
            return state
        time.sleep(0.05)


def launch_update_handoff(plan_or_paths, *, pid=None, cache_dir, log_path=None, spawn=None, timeout=45,
                          state_dir=None, notify=None, confirm_timeout=None) -> dict:
    """ZH: 生成固定脚本/参数并启动独立启动器：复核 plan 身份/路径/大小/SHA，原子写锁，等待原 PID 真正退出（由脚本完成），再交互启动一次已核验安装器；重复点击同一 plan 返回 duplicate=True 且不重复 spawn。失败抛 HandoffError(code=launcher_spawn_failed/launcher_failed/handoff_in_progress/...)，带 .log_path/.recovery_path。
    EN: Generate the fixed script/args and start the independent launcher: verify plan identity/path/size/SHA, atomically take a lock, wait for the original PID to truly exit (inside the script) and launch the verified installer interactively once; a repeated click for the same plan returns duplicate=True without spawning again. Failures raise HandoffError(code=...) carrying .log_path/.recovery_path."""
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
    with _LAUNCH_LOCK:
        mode, existing = _acquire_launch_lock(paths, plan, pid, timeout_f)
        if mode == "duplicate":
            lock, state = existing
            _append_log(lp, "duplicate launch request ignored; handoff already active for identity " + plan["identity"])
            return _duplicate_result(plan, paths, state)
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
                "install_form": plan["install_form"],
                "format": plan["format"],
                "original_pid": int(pid),
                "original_create_time_utc": create_utc,
                "timeout_seconds": timeout_f,
                "log_path": str(lp),
                "state_path": str(paths["state"]),
                # ZH: 只有生产默认路径（未注入 spawn/notify）才由脚本弹可见提示；测试注入 notify 时关闭脚本弹窗，避免阻塞。
                # EN: Only the production default path (no injected spawn/notify) shows the script prompt; injecting notify disables the script popup so tests never block.
                "interactive_prompt": bool(notify is None and spawn is None),
                "script_path": str(paths["script"]),
            }
            _atomic_write_json(paths["config"], config)
            _atomic_write_json(paths["state"], _initial_state(plan, int(pid), lp))
            argv = [_ps_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                    "-File", str(paths["script"]), "-ConfigPath", str(paths["config"])]
            try:
                if spawn is None:
                    proc = _default_spawn(argv, cwd=str(root))
                else:
                    proc = spawn(argv)
            except Exception as exc:
                msg = "launcher spawn failed: " + str(exc)
                err_state = _initial_state(plan, int(pid), lp)
                err_state.update({"status": "failed", "code": "launcher_spawn_failed", "message": msg, "updated_utc": _utc_now_text()})
                try:
                    _atomic_write_json(paths["state"], err_state)
                except Exception:
                    pass
                raise _failure_error(msg, "launcher_spawn_failed", paths, plan, lp, notify_fn) from exc
            launcher_pid = _proc_pid(proc)
            lock_doc = H._read_json(paths["lock"]) or {}
            lock_doc["launcher_pid"] = launcher_pid
            try:
                _atomic_write_json(paths["lock"], lock_doc)
            except Exception:
                pass
            _append_log(lp, "launcher spawned; launcher_pid=%s; argv=%r" % (launcher_pid, argv))
            if confirm_timeout is None:
                confirm = CONFIRM_TIMEOUT_SECONDS if spawn is None else 0.0
            else:
                confirm = max(0.0, float(confirm_timeout))
            state = _confirm_launcher_started(paths, proc, confirm, plan, int(pid), lp, notify_fn) if confirm > 0 else None
            if state is None:
                state = _initial_state(plan, int(pid), lp)
                if launcher_pid is not None:
                    state["launcher_pid"] = launcher_pid
            return {
                "ok": True,
                "started": True,
                "duplicate": False,
                "identity": plan["identity"],
                "installer_path": str(installer),
                "filename": plan["filename"],
                "version": plan.get("version", ""),
                "original_pid": int(pid),
                "launcher_pid": state.get("launcher_pid", launcher_pid),
                "installer_pid": state.get("installer_pid"),
                "status": state.get("status", "starting") if isinstance(state, dict) else "starting",
                "script_path": str(paths["script"]),
                "config_path": str(paths["config"]),
                "state_path": str(paths["state"]),
                "log_path": str(lp),
                "recovery_path": str(installer),
                "cache_dir": str(cache_resolved),
            }
        except H.HandoffError:
            raise
        except Exception as exc:
            err = _failure_error("unexpected launcher failure: " + str(exc), "launcher_failed", paths, plan, lp, notify_fn)
            raise err from exc

