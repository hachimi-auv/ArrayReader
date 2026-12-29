"""ZH: 软件更新偏好策略、旧配置迁移、一次性安装交接消费与退出自动安装能力判定。
EN: Software-update preference policy, legacy migration, one-shot installer handoff consumption and update-on-exit capability gating.

ZH: 设计约束（task-05 / task-06）：
  1. 四档模式 manual/check_startup/download_ask/update_on_exit 与 allow_network 总开关分开存储；自动档隐含联网，manual 可单独允许“点击立即检查时联网”。
  2. 权威状态只有一份：software_updates/mode + software_updates/allow_network（沿用旧键）+ policy_schema + policy_updated_utc。
  3. 旧版只有 allow_network 时：true -> check_startup，false/缺失 -> manual 离线；绝不迁移成自动下载或自动安装。
  4. 关闭网络/降档/换源/换通道/跳过/清缓存/稍后：撤销待安装计划与后台任务，generation 递增使旧令牌失效。
  5. 安装器交接文件 update_preference_handoff.json：严格白名单、一次性、原子 claim；仅正式安装版 GUI 的当前注册安装实例可消费。
  6. 退出自动安装默认生产禁用；只有候选机验证通过的构建版本 + 已验证生产后端才可启用；开发用无安装行为替身 + 显式开关测试。
  7. 本模块不启动安装器、不停止采集、不操作真实网络；是否真正请求由 lead 在完成 bootstrap 后按 plan 执行。

EN: Design constraints:
  1. Four modes manual/check_startup/download_ask/update_on_exit are stored separately from the allow_network master switch; automatic modes imply network, while manual can allow network only when the user clicks Check now.
  2. There is one authoritative state: software_updates/mode + software_updates/allow_network (legacy key kept) + policy_schema + policy_updated_utc.
  3. Legacy allow_network-only maps true -> check_startup and false/absent -> manual offline; it never migrates to auto-download or auto-install.
  4. Revoking network consent, lowering the mode, changing source/channel, skipping a version, clearing cache or choosing Later revokes pending plans/tasks and bumps the generation so old tokens fail.
  5. Installer handoff update_preference_handoff.json is strict-whitelisted, one-shot and atomically claimed; only a formal installed GUI instance matching the registered install location may consume it.
  6. Update-on-exit is disabled in production by default; only a candidate-validated build version plus a validated production backend may enable it; development uses a non-installing test double behind an explicit switch.
  7. This module never launches an installer, never stops capture and never touches the real network; the lead performs actual requests only after bootstrap and only per the returned plans.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

__all__ = [
    "MODES", "MODE_MANUAL", "MODE_CHECK_STARTUP", "MODE_DOWNLOAD_ASK", "MODE_UPDATE_ON_EXIT",
    "MODE_RANK", "AUTO_CHECK_MODES", "AUTO_DOWNLOAD_MODES", "MODE_LABELS",
    "MANUAL_OFFLINE_BADGE_ZH", "MANUAL_OFFLINE_BADGE_EN",
    "SETTING_MODE", "SETTING_ALLOW_NETWORK", "SETTING_POLICY_SCHEMA", "SETTING_POLICY_UPDATED",
    "POLICY_SCHEMA", "HANDOFF_NAME", "HANDOFF_KIND", "HANDOFF_SCHEMA", "HANDOFF_KEYS",
    "HANDOFF_TTL_SECONDS", "HANDOFF_FUTURE_SKEW_SECONDS", "EXIT_AUTO_VALIDATED_VERSIONS",
    "UpdatePolicyError", "RuntimeContext", "ExitAutoCapability", "PolicySnapshot", "EffectivePolicy",
    "HandoffResult", "BootstrapResult", "StartupDecision", "ManualCheckPlan", "AutoDownloadPlan",
    "CaptureBusyState", "ExitConditions", "ExitAutoDecision", "TaskToken", "PlanTicket",
    "PolicyChangeResult", "PolicySummary", "MemorySettingsBackend", "JsonSettingsBackend", "QtSettingsBackend",
    "UpdatePolicy", "ExitAutoLease", "ExitAutoTestDouble", "LeaseResult",
    "default_app_data_dir", "handoff_path", "current_runtime_context", "read_registered_install_dir",
    "resolve_exit_auto_capability", "build_handoff_doc", "validate_handoff_doc", "write_update_preference_handoff",
    "read_update_preference_handoff", "is_remote_source",
]

# ---------------------------------------------------------------------------
# Constants | ZH: 常量与白名单
# ---------------------------------------------------------------------------
MODE_MANUAL = "manual"
MODE_CHECK_STARTUP = "check_startup"
MODE_DOWNLOAD_ASK = "download_ask"
MODE_UPDATE_ON_EXIT = "update_on_exit"
MODES = (MODE_MANUAL, MODE_CHECK_STARTUP, MODE_DOWNLOAD_ASK, MODE_UPDATE_ON_EXIT)
MODE_RANK = {MODE_MANUAL: 0, MODE_CHECK_STARTUP: 1, MODE_DOWNLOAD_ASK: 2, MODE_UPDATE_ON_EXIT: 3}
AUTO_CHECK_MODES = (MODE_CHECK_STARTUP, MODE_DOWNLOAD_ASK, MODE_UPDATE_ON_EXIT)
AUTO_DOWNLOAD_MODES = (MODE_DOWNLOAD_ASK, MODE_UPDATE_ON_EXIT)
MODE_LABELS = {
    MODE_MANUAL: {"zh": "手动检查", "en": "Manual check"},
    MODE_CHECK_STARTUP: {"zh": "每次启动时检查", "en": "Check at startup"},
    MODE_DOWNLOAD_ASK: {"zh": "自动下载，安装前询问", "en": "Download automatically, ask before installing"},
    MODE_UPDATE_ON_EXIT: {"zh": "退出时自动更新", "en": "Update automatically on exit"},
}
MANUAL_OFFLINE_BADGE_ZH = "仅手动 · 未授权联网"
MANUAL_OFFLINE_BADGE_EN = "Manual only · network off"

SETTING_MODE = "software_updates/mode"
SETTING_ALLOW_NETWORK = "software_updates/allow_network"
SETTING_POLICY_SCHEMA = "software_updates/policy_schema"
SETTING_POLICY_UPDATED = "software_updates/policy_updated_utc"
POLICY_SCHEMA = 1

HANDOFF_NAME = "update_preference_handoff.json"
HANDOFF_KIND = "arrayreader.update.preference_handoff"
HANDOFF_SCHEMA = 1
HANDOFF_KEYS = ("schema", "kind", "mode", "allow_network", "explicit", "one_shot", "created_utc")
HANDOFF_TTL_SECONDS = 24 * 60 * 60
HANDOFF_FUTURE_SKEW_SECONDS = 120
HANDOFF_MAX_BYTES = 2048
CLAIM_PREFIX = ".update_preference_handoff.claim."
CLAIM_SUFFIX = ".json"
BOOTSTRAP_LOCK_NAME = "update_preference_bootstrap.lock"
BOOTSTRAP_LOCK_KIND = "arrayreader.update_preference_bootstrap_lock"
BOOTSTRAP_LOCK_TTL_SECONDS = 8.0
BOOTSTRAP_LOCK_WAIT_SECONDS = 4.0

# ZH: 生产退出自动安装白名单：只有候选机验证通过并显式登记的版本才可启用；当前构建为空 → 生产默认禁用。
# EN: Production update-on-exit allowlist: only candidate-validated, explicitly registered versions may enable it; empty in this build so production is disabled by default.
EXIT_AUTO_VALIDATED_VERSIONS = frozenset()
INSTALLER_APP_ID = "{B7A7C55F-0C65-4B4D-9B03-53A6AA88E1D1}"
APP_DATA_DIR_ENV = "ARRAYREADER_APP_DATA_DIR"
OFFLINE_ENV = "ARRAYREADER_OFFLINE"

PROCESS_GUI = "gui"
PROCESS_SELF_CHECK = "self_check"
PROCESS_CLI = "cli"
PROCESS_HELPER = "helper"
CLI_FLAGS = ("--self-check", "--version", "--screenshots", "--trace", "--interop", "--version-out")
HELPER_FLAGS = ("--update-close-helper", "--update-handoff-helper", "--update-launcher-helper")
UTC_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class UpdatePolicyError(ValueError):
    """ZH: 更新策略错误（code 稳定，便于测试与 UI 判断）。 EN: Update-policy error with a stable code for tests and UI."""

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code or message


def _need(cond: bool, message: str, code: str) -> None:
    if not cond:
        raise UpdatePolicyError(message, code)


# ---------------------------------------------------------------------------
# Time / parsing helpers | ZH: 时间与解析
# ---------------------------------------------------------------------------
def _epoch_to_utc(ts: float) -> datetime:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc)


def _utc_text(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(text: Any) -> Optional[datetime]:
    s = str(text or "").strip()
    if not UTC_Z_RE.match(s):
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _is_utc(text: Any) -> bool:
    return _parse_utc(text) is not None


def _parse_bool(value: Any) -> Optional[bool]:
    """ZH: 旧/新配置布尔解析；无法识别返回 None（调用方必须 fail-closed）。 EN: Parse legacy/new boolean values; returns None when unrecognised so callers fail closed."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", "none", "null"):
        return False
    return None


def _norm_path(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(os.path.expandvars(os.path.expanduser(s)))))
    except Exception:
        return ""


def is_remote_source(source: Any) -> bool:
    """ZH: 是否远程 HTTP(S) 源；本地受信任目录返回 False。 EN: Whether the source is remote HTTP(S); local trusted folders return False."""
    s = str(source or "").strip().lower()
    return s.startswith("http://") or s.startswith("https://")


def default_app_data_dir() -> Path:
    r"""ZH: 应用数据目录，与 update_handoff.app_data_dir 和安装器 {localappdata}\ArrayLab\ArrayReader 一致；可用 ARRAYREADER_APP_DATA_DIR 覆盖（仅测试/隔离）。
    EN: App data directory matching update_handoff.app_data_dir and the installer {localappdata}\ArrayLab\ArrayReader; override with ARRAYREADER_APP_DATA_DIR for tests/isolation only."""
    override = os.environ.get(APP_DATA_DIR_ENV, "").strip()
    if override:
        return Path(override)
    if os.name == "nt" or sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ArrayLab" / "ArrayReader"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ArrayLab" / "ArrayReader"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "ArrayLab" / "ArrayReader"


def handoff_path(data_dir: Any = None) -> Path:
    """ZH: 一次性更新偏好交接文件路径。 EN: Path of the one-shot update-preference handoff file."""
    base = Path(data_dir) if data_dir is not None else default_app_data_dir()
    return base / HANDOFF_NAME


# ---------------------------------------------------------------------------
# Runtime context and install identity | ZH: 运行上下文与安装身份
# ---------------------------------------------------------------------------
def _detect_process_kind(argv: Iterable[str]) -> str:
    args = [str(a) for a in argv]
    if any(a in HELPER_FLAGS or a.startswith("--update-helper") for a in args):
        return PROCESS_HELPER
    if any(a in CLI_FLAGS or a.startswith("--version=") or a.startswith("--self-check=") for a in args):
        return PROCESS_CLI
    return PROCESS_GUI


def _env_truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def read_registered_install_dir() -> str:
    """ZH: 只读当前用户卸载注册表 InstallLocation（不写注册表）；失败返回空串，调用方应 fail-closed。
    EN: Read-only lookup of the per-user uninstall InstallLocation (never writes the registry); empty string on failure so callers fail closed."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg  # type: ignore
        key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\%s_is1" % INSTALLER_APP_ID
        views = [winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
                 winreg.KEY_READ | getattr(winreg, "KEY_WOW64_32KEY", 0), winreg.KEY_READ]
        for view in views:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, view) as k:
                    loc, _typ = winreg.QueryValueEx(k, "InstallLocation")
                if isinstance(loc, str) and loc.strip():
                    return loc
            except OSError:
                continue
    except Exception:
        return ""
    return ""


@dataclass(frozen=True)
class RuntimeContext:
    """ZH: 运行实例身份；交接消费与自动联网都据此 fail-closed。 EN: Running-instance identity used to fail closed for handoff consumption and automatic network activity."""

    frozen: bool = False
    install_form: str = "source"          # source | portable | installer
    install_dir: str = ""
    registered_install_dir: str = ""      # empty = unavailable -> fail closed for handoff
    process_kind: str = PROCESS_GUI      # gui | self_check | cli | helper
    offline: bool = False
    is_windows: bool = True

    def handoff_eligibility(self) -> tuple[bool, str]:
        """ZH: 是否允许消费安装器交接文件；便携/源码/CLI/自检/辅助进程/其他安装实例均拒绝且不触碰文件。 EN: Whether this instance may consume the installer handoff; portable/source/CLI/self-check/helper/other install instances are refused without touching the file."""
        if self.process_kind != PROCESS_GUI:
            return False, "not_gui_process"
        if not self.is_windows:
            return False, "unsupported_platform"
        if not self.frozen:
            return False, "source_build" if self.install_form in ("source", "development", "") else "portable_build"
        if self.install_form != "installer":
            return False, "portable_build"
        if not self.install_dir or not self.registered_install_dir:
            return False, "install_identity_unavailable"
        if _norm_path(self.install_dir) != _norm_path(self.registered_install_dir):
            return False, "other_install_instance"
        return True, ""


def current_runtime_context(*, argv: Optional[Iterable[str]] = None, environ: Optional[Mapping[str, str]] = None,
                           frozen: Optional[bool] = None, install_dir: Any = None, install_form: Optional[str] = None,
                           registered_install_dir: Any = None, process_kind: Optional[str] = None,
                           offline: Optional[bool] = None, is_windows: Optional[bool] = None) -> RuntimeContext:
    """ZH: 为真实 GUI 进程构造上下文；测试/隔离请显式传参，避免读取真实注册表。 EN: Build the context for the real GUI process; tests/isolation pass explicit values so the real registry is never read."""
    env = os.environ if environ is None else environ
    args = list(sys.argv[1:] if argv is None else argv)
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    win = (sys.platform == "win32") if is_windows is None else bool(is_windows)
    base = Path(install_dir) if install_dir is not None else (Path(sys.executable).resolve().parent if is_frozen else Path(__file__).resolve().parents[1])
    form = install_form
    if form is None:
        if not is_frozen:
            form = "source"
        else:
            try:
                from .software_update import detect_install_form  # lazy; never imported for source runs
                form = detect_install_form(base, frozen=True)
            except Exception:
                form = "portable"
    if registered_install_dir is not None:
        registered = str(registered_install_dir)
    elif is_frozen and win:
        registered = read_registered_install_dir()
    else:
        registered = ""
    kind = process_kind if process_kind is not None else _detect_process_kind(args)
    is_offline = bool(offline) if offline is not None else (_env_truthy(env.get(OFFLINE_ENV)) or "--offline" in args)
    return RuntimeContext(frozen=is_frozen, install_form=form, install_dir=str(base), registered_install_dir=registered,
                          process_kind=kind, offline=is_offline, is_windows=win)


# ---------------------------------------------------------------------------
# Exit auto capability | ZH: 退出自动安装能力判定
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ExitAutoCapability:
    """ZH: 退出自动安装能力结果；available=False 时调用方必须按下载后确认处理，不得伪装可用。 EN: Update-on-exit capability; when available=False callers must fall back to download-and-confirm and never pretend it is available."""

    available: bool
    reason_code: str
    reason_en: str
    reason_zh: str
    enabled_by: str = ""                 # "" | validated_build | dev_test_double
    test_double: bool = False
    requirements: dict = field(default_factory=dict)


class ExitAutoTestDouble:
    """ZH: 无安装行为的退出自动更新替身：仅用于开发/隔离模型测试；永不启动安装器或修改系统。 EN: Non-installing update-on-exit test double for isolated development/model tests only; it never launches an installer or modifies the system."""

    test_double = True
    validated_for_production = False
    launches_installer = False

    def __init__(self, name: str = "noop-exit-auto-double"):
        self.name = name
        self.calls: list[dict] = []

    def describe(self) -> dict:
        return {"name": self.name, "test_double": True, "validated_for_production": False, "launches_installer": False, "calls": len(self.calls)}

    def would_install(self, *args, **kwargs):
        """ZH: 替身不执行任何安装，只记录调用供断言。 EN: The double performs no installation; it only records the call for assertions."""
        self.calls.append({"args": len(args), "kwargs": sorted(kwargs.keys())})
        return False


def _default_app_version() -> str:
    try:
        from .version import APP_VERSION  # lazy import to avoid heavy startup side effects
        return str(APP_VERSION)
    except Exception:
        try:
            doc = json.loads((Path(__file__).resolve().parent / "build_info.json").read_text(encoding="utf-8-sig"))
            return str(doc.get("version") or "0")
        except Exception:
            return "0"


def resolve_exit_auto_capability(runtime: RuntimeContext, *, backend: Any = None,
                                 validated_versions: Optional[Iterable[str]] = None,
                                 dev_override: bool = False, app_version: Optional[str] = None,
                                 channel: str = "stable", source_mode: str = "official",
                                 validated_builds: Optional[Iterable[str]] = None) -> ExitAutoCapability:
    """ZH: 退出自动安装能力判定。生产要求：Windows 正式安装版、稳定官方通道、GUI、在线、构建版本在验证白名单、真实且已验证的生产后端；当前构建白名单为空 → 默认禁用。开发替身仅在接受 source 运行且注入 test_double 后端并显式 dev_override 时可用；生产/frozen 构建忽略替身。
    EN: Update-on-exit capability decision. Production requires Windows installed build, official stable channel, GUI, online, build version in the validated allowlist and a real validated production backend; the allowlist is empty in this build so it is disabled by default. A development test double is enabled only for unfrozen source runs with an injected test_double backend and explicit dev_override; frozen/production builds ignore the double."""
    version = str(app_version or _default_app_version())
    allow = set(str(v) for v in (validated_versions if validated_versions is not None else EXIT_AUTO_VALIDATED_VERSIONS))
    builds = set(str(v) for v in (validated_builds if validated_builds is not None else ()))
    backend_double = bool(getattr(backend, "test_double", False))
    backend_prod = bool(backend is not None and not backend_double and getattr(backend, "validated_for_production", False))
    req = {
        "windows": bool(runtime.is_windows), "gui": runtime.process_kind == PROCESS_GUI,
        "online": not runtime.offline, "frozen": bool(runtime.frozen), "install_form": runtime.install_form,
        "channel": str(channel or "stable"), "source_mode": str(source_mode or "official"),
        "app_version": version, "build_validated": version in allow or version in builds,
        "backend": ("test_double" if backend_double else ("production" if backend is not None else "none")),
        "backend_production_validated": backend_prod, "dev_override": bool(dev_override),
    }

    def fail(code: str, en: str, zh: str) -> ExitAutoCapability:
        return ExitAutoCapability(False, code, en, zh, "", backend_double, req)

    # ZH: 开发替身路径：仅非冻结源码运行 + 显式开关 + test_double 后端；任何 frozen 构建都不得用替身启用。
    # EN: Development double path: unfrozen source run + explicit switch + test_double backend; frozen builds can never enable via a double.
    if (dev_override and (not runtime.frozen) and backend_double and runtime.install_form in ("source", "development")
            and runtime.is_windows and runtime.process_kind == PROCESS_GUI and not runtime.offline
            and str(channel or "stable") == "stable" and str(source_mode or "official") == "official"):
        return ExitAutoCapability(True, "dev_test_double", "Development test double only; it never installs.",
                                  "仅开发测试替身；不会执行真实安装。", "dev_test_double", True, req)
    if dev_override and runtime.frozen:
        return fail("dev_override_ignored_frozen", "Development override is ignored in frozen builds.", "冻结构建忽略开发开关。")
    if not runtime.is_windows:
        return fail("unsupported_platform", "Update-on-exit is supported on Windows only.", "仅 Windows 支持退出时自动更新。")
    if runtime.process_kind != PROCESS_GUI:
        return fail("not_gui_process", "Automatic install on exit is only available in the GUI process.", "仅图形界面主进程可执行退出时自动安装。")
    if runtime.offline:
        return fail("offline_mode", "Offline mode never schedules automatic installation.", "离线模式不安排自动安装。")
    if not runtime.frozen:
        return fail("not_frozen_build", "Update-on-exit requires a formal installed build.", "退出时自动更新仅支持正式安装版。")
    if runtime.install_form != "installer":
        return fail("portable_build", "Portable builds only support download and confirm.", "便携版仅支持下载后确认安装。")
    if str(channel or "stable") != "stable":
        return fail("beta_channel_not_supported", "Update-on-exit is limited to the official stable channel.", "退出时自动更新仅限官方稳定通道。")
    if str(source_mode or "official") != "official":
        return fail("custom_source_not_supported", "Custom sources only support download and confirm.", "自定义源仅支持下载后确认安装。")
    if backend is None:
        return fail("no_backend", "No validated update-on-exit backend is wired.", "未接入已验证的退出自动安装后端。")
    if backend_double:
        return fail("test_double_not_allowed", "A test double cannot enable production update-on-exit.", "测试替身不能启用生产退出自动安装。")
    if not req["build_validated"]:
        return fail("build_not_validated", "This build has not passed candidate validation for update-on-exit.", "此构建尚未通过退出自动更新的候选机验证。")
    if not getattr(backend, "validated_for_production", False):
        return fail("backend_not_validated", "The update-on-exit backend is not validated for production.", "退出自动安装后端未通过生产验证。")
    return ExitAutoCapability(True, "validated_build", "Update-on-exit is enabled for this validated build.",
                              "此已验证构建已启用退出时自动更新。", "validated_build", False, req)


# ---------------------------------------------------------------------------
# Settings backends | ZH: 设置后端（内存 / JSON 测试替身 / Qt QSettings）
# ---------------------------------------------------------------------------
def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """ZH: 同目录唯一临时文件写入 + fsync + os.replace；失败清理临时文件。 EN: Write a unique sibling temp file, fsync, then os.replace; temp is cleaned on failure."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-" + secrets.token_hex(6))
    fd = None
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            fd = None
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # ZH: Windows 上并发读写/安全软件短暂占用目标时重试 replace，避免误报写失败。
        # EN: Retry replace on Windows when concurrent readers/AV briefly hold the target, avoiding false write failures.
        for attempt in range(5):
            try:
                os.replace(str(tmp), str(path))
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
        try:
            if os.name != "nt":
                dfd = os.open(str(path.parent), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
        except OSError:
            pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


class MemorySettingsBackend:
    """ZH: 内存设置后端（测试用），支持注入写失败与快照。 EN: In-memory settings backend for tests with injectable write failures and snapshots."""

    def __init__(self, initial: Optional[Mapping[str, Any]] = None, *, fail_writes: bool = False):
        self._data: dict[str, str] = {}
        for k, v in (initial or {}).items():
            self._data[str(k)] = self._text(v)
        self.fail_writes = bool(fail_writes)
        self.write_count = 0
        self.reads = 0
        self._lock = threading.RLock()

    @staticmethod
    def _text(value: Any) -> str:
        if isinstance(value, bool):
            return "1" if value else "0"
        return "" if value is None else str(value)

    def read(self, key: str, default: Any = "") -> Any:
        with self._lock:
            self.reads += 1
            return self._data.get(str(key), default)

    def contains(self, key: str) -> bool:
        with self._lock:
            return str(key) in self._data

    def write_batch(self, mapping: Mapping[str, Any]) -> tuple[bool, str]:
        with self._lock:
            if self.fail_writes:
                return False, "write_failed"
            for k, v in mapping.items():
                self._data[str(k)] = self._text(v)
            self.write_count += 1
            return True, ""

    def snapshot(self) -> dict[str, str]:
        with self._lock:
            return dict(self._data)


class JsonSettingsBackend:
    """ZH: JSON 设置后端（仅隔离测试/工具使用）；原子替换并回读校验。 EN: JSON settings backend for isolated tests/tooling only; atomic replace with read-back verification."""

    def __init__(self, path: Any, *, fail_writes: bool = False):
        self.path = Path(path)
        self.fail_writes = bool(fail_writes)
        self.write_count = 0
        self._lock = threading.RLock()

    def _load(self, *, strict: bool = False) -> dict[str, str]:
        try:
            raw = self.path.read_text(encoding="utf-8-sig")
            doc = json.loads(raw) if raw.strip() else {}
            if not isinstance(doc, dict):
                if strict:
                    raise ValueError("settings root is not an object")
                return {}
            return {str(k): ("" if v is None else str(v)) for k, v in doc.items()}
        except FileNotFoundError:
            return {}
        except Exception:
            if strict:
                raise
            return {}

    def read(self, key: str, default: Any = "") -> Any:
        with self._lock:
            return self._load().get(str(key), default)

    def contains(self, key: str) -> bool:
        with self._lock:
            return str(key) in self._load()

    def write_batch(self, mapping: Mapping[str, Any]) -> tuple[bool, str]:
        with self._lock:
            if self.fail_writes:
                return False, "write_failed"
            try:
                data = self._load(strict=True)
            except Exception as exc:
                return False, "read_failed:" + type(exc).__name__
            for k, v in mapping.items():
                data[str(k)] = "" if v is None else str(v)
            try:
                _atomic_write_bytes(self.path, json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"))
                check = self._load(strict=True)
                for k, v in mapping.items():
                    if check.get(str(k)) != ("" if v is None else str(v)):
                        return False, "verify_failed"
                self.write_count += 1
                return True, ""
            except Exception as exc:
                return False, "write_failed:" + type(exc).__name__


class QtSettingsBackend:
    """ZH: QSettings 适配器：写入后 sync，检查 status()==NoError 并回读校验；失败回滚旧值。 EN: QSettings adapter: sync after writing, check status()==NoError and read back; roll back old values on failure."""

    def __init__(self, settings: Any):
        self.settings = settings
        self.write_count = 0
        self._lock = threading.RLock()
        self.last_error = ""

    def _status_ok(self) -> bool:
        try:
            st = self.settings.status()
            return st == getattr(type(self.settings), "NoError", 0) or int(st) == 0
        except Exception:
            return False

    def read(self, key: str, default: Any = "") -> Any:
        with self._lock:
            try:
                v = self.settings.value(key, default)
                return default if v is None else v
            except Exception:
                return default

    def contains(self, key: str) -> bool:
        with self._lock:
            try:
                return bool(self.settings.contains(key))
            except Exception:
                return False

    def write_batch(self, mapping: Mapping[str, Any]) -> tuple[bool, str]:
        with self._lock:
            old: dict[str, tuple[bool, Any]] = {}
            try:
                for k in mapping:
                    old[k] = (self.contains(k), self.read(k, ""))
                for k, v in mapping.items():
                    self.settings.setValue(k, str(v))
                self.settings.sync()
                if not self._status_ok():
                    self.last_error = "qsettings_status_error"
                    self._rollback(old)
                    return False, self.last_error
                for k, v in mapping.items():
                    if (not self.contains(k)) or str(self.read(k, "")) != str(v):
                        self.last_error = "qsettings_verify_failed"
                        self._rollback(old)
                        return False, self.last_error
                self.write_count += 1
                self.last_error = ""
                return True, ""
            except Exception as exc:
                self.last_error = "qsettings_write_failed:" + type(exc).__name__
                self._rollback(old)
                return False, self.last_error

    def _rollback(self, old: Mapping[str, tuple[bool, Any]]) -> None:
        try:
            for k, (existed, value) in old.items():
                if existed:
                    self.settings.setValue(k, value)
                else:
                    self.settings.remove(k)
            self.settings.sync()
        except Exception:
            pass


def _coerce_backend(backend: Any) -> Any:
    if backend is None:
        return MemorySettingsBackend()
    if hasattr(backend, "read") and hasattr(backend, "write_batch") and hasattr(backend, "contains"):
        return backend
    if hasattr(backend, "value") and hasattr(backend, "setValue") and hasattr(backend, "sync"):
        return QtSettingsBackend(backend)
    raise UpdatePolicyError("unsupported settings backend", "bad_backend")


# ---------------------------------------------------------------------------
# Handoff document | ZH: 一次性更新偏好交接文件
# ---------------------------------------------------------------------------
def build_handoff_doc(mode: str, allow_network: bool, *, created_utc: Optional[str] = None,
                      now_fn: Optional[Callable[[], float]] = None) -> dict:
    """ZH: 构造白名单交接文档；仅显式选择才可写（explicit/one_shot 恒为 true）；自动档必须 allow_network=true。 EN: Build the whitelisted handoff document; only explicit choices may be written (explicit/one_shot always true); automatic modes require allow_network=true."""
    _need(mode in MODES, "invalid update mode", "invalid_mode")
    _need(isinstance(allow_network, bool), "allow_network must be a boolean", "invalid_allow_network")
    if mode in AUTO_CHECK_MODES:
        _need(allow_network, "automatic update modes require network authorisation", "auto_mode_requires_network")
    if created_utc is None:
        created_utc = _utc_text(_epoch_to_utc((now_fn or time.time)()))
    _need(_is_utc(created_utc), "created_utc must be YYYY-MM-DDTHH:MM:SSZ", "bad_created_utc")
    return {
        "schema": HANDOFF_SCHEMA,
        "kind": HANDOFF_KIND,
        "mode": mode,
        "allow_network": allow_network,
        "explicit": True,
        "one_shot": True,
        "created_utc": created_utc,
    }


def _reject_duplicate_keys(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _reject_constant(value):
    raise ValueError("non-finite number")


def _validate_handoff_obj(doc: dict) -> tuple[Optional[dict], str, str]:
    keys = set(doc.keys())
    allowed = set(HANDOFF_KEYS)
    if keys - allowed:
        return None, "unexpected_fields", "handoff contains fields outside the whitelist"
    if "schema" not in doc:
        return None, "bad_schema", "handoff schema is missing"
    if type(doc.get("schema")) is not int:
        return None, "bad_schema", "handoff schema must be an integer"
    schema = doc["schema"]
    if schema != HANDOFF_SCHEMA:
        return None, "unknown_schema", "unsupported handoff schema"
    if "kind" not in doc or doc.get("kind") != HANDOFF_KIND:
        return None, "unknown_kind", "unsupported handoff kind"
    missing = [k for k in HANDOFF_KEYS if k not in doc]
    if missing:
        return None, "incomplete", "handoff is missing required fields"
    mode = doc.get("mode")
    if not isinstance(mode, str) or mode not in MODES:
        return None, "unknown_mode", "unsupported update mode in handoff"
    if type(doc.get("allow_network")) is not bool:
        return None, "bad_types", "allow_network must be a boolean"
    if type(doc.get("explicit")) is not bool:
        return None, "bad_types", "explicit must be a boolean"
    if type(doc.get("one_shot")) is not bool:
        return None, "bad_types", "one_shot must be a boolean"
    if doc.get("explicit") is not True:
        return None, "explicit_required", "handoff must be an explicit user choice"
    if doc.get("one_shot") is not True:
        return None, "one_shot_required", "handoff must be one-shot"
    created = doc.get("created_utc")
    if not isinstance(created, str) or not _is_utc(created):
        return None, "bad_created_utc", "created_utc must be YYYY-MM-DDTHH:MM:SSZ"
    if mode in AUTO_CHECK_MODES and doc.get("allow_network") is not True:
        return None, "invalid_invariants", "automatic modes require allow_network=true"
    return dict(doc), "", ""


def validate_handoff_doc(raw: Any) -> tuple[Optional[dict], str, str]:
    """ZH: 严格校验交接文档（白名单/类型/不变量）；返回 (doc, error_code, message)。不接受额外字段、重复键、未知 schema/kind、非显式或非一次性文件。
    EN: Strictly validate a handoff document (whitelist/types/invariants); returns (doc, error_code, message). Extra fields, duplicate keys, unknown schema/kind, non-explicit or non-one-shot files are rejected."""
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > HANDOFF_MAX_BYTES:
            return None, "corrupt", "handoff file is too large"
        try:
            text = bytes(raw).decode("utf-8-sig")
        except Exception:
            return None, "corrupt", "handoff file is not valid UTF-8"
    elif isinstance(raw, str):
        if len(raw.encode("utf-8")) > HANDOFF_MAX_BYTES:
            return None, "corrupt", "handoff file is too large"
        text = raw
    elif isinstance(raw, dict):
        return _validate_handoff_obj(raw)
    else:
        return None, "corrupt", "handoff content is missing"
    if not text.strip():
        return None, "corrupt", "handoff file is empty"
    try:
        parsed = json.loads(text, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_constant)
    except Exception:
        return None, "corrupt", "handoff file is not strict JSON"
    if not isinstance(parsed, dict):
        return None, "corrupt", "handoff root must be an object"
    return _validate_handoff_obj(parsed)


def read_update_preference_handoff(path_or_dir: Any) -> tuple[Optional[dict], str, str]:
    """ZH: 只读检查交接文件（不 claim、不删除）；返回 (doc, status, detail)。 EN: Read-only inspection of the handoff file (no claim, no delete); returns (doc, status, detail)."""
    p = Path(path_or_dir)
    if p.is_dir():
        p = p / HANDOFF_NAME
    try:
        if not p.exists():
            return None, "no_handoff", ""
        if not p.is_file():
            return None, "corrupt", "handoff path is not a regular file"
        data = p.read_bytes()
    except OSError as exc:
        return None, "unreadable", type(exc).__name__
    return validate_handoff_doc(data)


def write_update_preference_handoff(data_dir: Any, mode: str, allow_network: bool, *,
                                    created_utc: Optional[str] = None, now_fn: Optional[Callable[[], float]] = None) -> Path:
    """ZH: 原子写入一次性交接文件（仅测试/工具；安装器由 Inno 自己写同格式）。 EN: Atomically write the one-shot handoff (tests/tooling only; the installer writes the same format in Inno)."""
    doc = build_handoff_doc(mode, allow_network, created_utc=created_utc, now_fn=now_fn)
    text = json.dumps(doc, ensure_ascii=True, separators=(",", ":"))
    path = handoff_path(data_dir)
    _atomic_write_bytes(path, text.encode("ascii"))
    return path


# ---------------------------------------------------------------------------
# Policy data objects | ZH: 策略与决策数据结构
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PolicySnapshot:
    mode: str = MODE_MANUAL
    allow_network: bool = False
    schema: int = POLICY_SCHEMA
    updated_utc: str = ""
    migrated_from: str = "fresh_default"
    needs_confirmation: bool = False
    issue: str = ""


@dataclass(frozen=True)
class HandoffResult:
    status: str = "no_handoff"
    applied: bool = False
    claimed: bool = False
    mode: str = ""
    requested_mode: str = ""
    allow_network: bool = False
    downgraded: bool = False
    needs_user_confirmation: bool = False
    suppress_auto_network: bool = False
    created_utc: str = ""
    detail: str = ""
    reason_en: str = ""
    reason_zh: str = ""
    raced: bool = False


@dataclass(frozen=True)
class EffectivePolicy:
    requested_mode: str
    mode: str
    allow_network: bool
    startup_check: bool
    auto_download: bool
    install_prompt: bool
    exit_auto_requested: bool
    exit_auto_install: bool
    exit_auto_capability: ExitAutoCapability
    fallback_from: str
    reason_code: str
    reason_en: str
    reason_zh: str
    shows_manual_offline_badge: bool
    needs_confirmation: bool
    runtime_offline: bool
    network_available_now: bool
    startup_check_now: bool
    manual_remote_requires_consent: bool
    generation: int = 0


@dataclass(frozen=True)
class BootstrapResult:
    snapshot: PolicySnapshot
    effective: EffectivePolicy
    handoff: HandoffResult
    persisted: bool
    persist_error: str
    changed: bool
    needs_confirmation: bool
    suppress_auto_network: bool
    generation: int
    migration: str


@dataclass(frozen=True)
class StartupDecision:
    allowed: bool
    should_check: bool
    mode: str
    allow_network: bool
    generation: int
    reason_code: str
    reason_en: str
    reason_zh: str
    already_checked_this_session: bool = False


@dataclass(frozen=True)
class ManualCheckPlan:
    allowed: bool
    network_needed: bool
    requires_network_consent: bool
    source_is_remote: bool
    mode: str
    allow_network: bool
    reason_code: str
    reason_en: str
    reason_zh: str


@dataclass(frozen=True)
class CaptureBusyState:
    """ZH: 采集/录制繁忙只用于推迟自动下载，绝不允许停止采集或录制。 EN: Capture/recording busy state is used only to defer auto-download; it never permits stopping capture or recording."""

    recording: bool = False
    high_load_acquisition: bool = False
    acquisition_active: bool = False
    firmware_busy: bool = False


@dataclass(frozen=True)
class AutoDownloadPlan:
    allowed: bool
    deferred: bool
    mode: str
    generation: int
    reason_code: str
    reason_en: str
    reason_zh: str


@dataclass(frozen=True)
class TaskToken:
    token_id: str
    kind: str
    trigger: str
    generation: int
    issued_utc: str


@dataclass(frozen=True)
class PlanTicket:
    token_id: str
    generation: int
    identity_hash: str
    version: str
    mode: str
    purpose: str
    exit_auto_eligible: bool
    created_utc: str


@dataclass(frozen=True)
class ExitConditions:
    """ZH: 退出时自动安装的全部前置条件；任何繁忙/不明/非正常退出都不得执行，忙状态会撤销本次计划。 EN: All preconditions for update-on-exit; any busy/unknown/non-normal exit blocks execution, and busy conditions revoke this exit plan."""

    user_initiated_normal_exit: bool = True
    prompt_not_seen: bool = False
    skip_this_time: bool = False
    exit_cancelled: bool = False
    system_shutdown: bool = False
    external_close_request: bool = False
    upgrade_handoff: bool = False
    logoff: bool = False
    hidden_background: bool = False
    test_exit: bool = False
    acquisition_active: bool = False
    recording: bool = False
    save_pending: bool = False
    unconfirmed_stop: bool = False
    firmware_busy: bool = False
    unsaved_work: bool = False
    other_instances: int = 0
    instance_state_known: bool = True
    setting_changed: bool = False
    plan_validation_failed: bool = False


@dataclass(frozen=True)
class ExitAutoDecision:
    allowed: bool
    reason_code: str
    reason_en: str
    reason_zh: str
    mode: str
    generation: int
    ticket: Optional[PlanTicket] = None
    identity: Optional[dict] = None
    version: str = ""
    revoked_plan: bool = False
    exit_auto_claimed: bool = False
    capability: Optional[ExitAutoCapability] = None
    effective: Optional[EffectivePolicy] = None


@dataclass(frozen=True)
class PolicyChangeResult:
    ok: bool
    applied: bool
    changed: bool
    requested_mode: str
    mode: str
    allow_network: bool
    downgraded_from: str
    persist_error: str
    reason_code: str
    reason_en: str
    reason_zh: str
    revoked_tasks: int
    revoked_plan: bool
    generation: int
    needs_confirmation: bool
    effective: Optional[EffectivePolicy] = None
    snapshot: Optional[PolicySnapshot] = None


@dataclass(frozen=True)
class PolicySummary:
    mode: str
    requested_mode: str
    allow_network: bool
    mode_zh: str
    mode_en: str
    reason_code: str
    reason_zh: str
    reason_en: str
    startup_check: bool
    auto_download: bool
    exit_auto_install: bool
    exit_auto_available: bool
    exit_auto_reason_code: str
    exit_auto_reason_zh: str
    exit_auto_reason_en: str
    needs_confirmation: bool
    manual_remote_requires_consent: bool
    generation: int
    pending_plan_version: str = ""
    pending_plan_exit_auto: bool = False
    running_tasks: int = 0
    suppress_auto_network: bool = False
    offline: bool = False
    badge_zh: str = ""
    badge_en: str = ""


@dataclass
class _PolicyState:
    generation: int = 0
    tasks: dict = field(default_factory=dict)
    plan: Optional[PlanTicket] = None
    plan_identity: Optional[dict] = None
    exit_auto_claimed: bool = False
    exit_auto_started: bool = False
    startup_claimed: bool = False
    invalidations: int = 0
    last_invalidation_reason: str = ""


@dataclass
class _LoadedPolicy:
    snapshot: PolicySnapshot
    should_persist: bool = False
    persisted: bool = False
    persist_network_only: str = ""
    saved_updated_utc: str = ""
    issue: str = ""
    needs_confirmation: bool = False


# ---------------------------------------------------------------------------
# Reason texts | ZH: 原因中英文（UI 可直接复用或映射 i18n key）
# ---------------------------------------------------------------------------
_REASONS = {
    "manual_default_offline": ("Fresh default: manual checks only and network is not authorised.", "全新安装默认：仅手动检查，未授权联网。"),
    "manual_offline": ("Manual checks only; network is not authorised.", "仅手动检查，未授权联网。"),
    "manual_online_only": ("Manual checks only; network is used only when you click Check now.", "仅手动检查；只有点击“立即检查”时才联网。"),
    "legacy_unauthorized": ("Migrated from the legacy version: manual checks only, network not authorised.", "由旧版未授权联网迁移：仅手动检查，未授权联网。"),
    "legacy_authorized_to_startup": ("Migrated from the legacy network consent: check once at each startup; download and install still need confirmation.", "由旧版联网授权迁移为每次启动各检查一次；下载和安装仍需确认。"),
    "startup_check_authorized": ("Check once at each normal startup; download and install need manual confirmation.", "每次正常启动检查一次；下载和安装需手动确认。"),
    "auto_download_ask": ("Check at startup, download and verify in the background, then ask before installing.", "启动时检查并在后台下载校验；安装前询问。"),
    "exit_auto_validated": ("Check at startup, download in the background, and install on a normal user exit when idle.", "启动时检查并后台下载；在用户主动正常退出且空闲时自动安装。"),
    "exit_auto_dev_double": ("Development test double only; no real installation is performed.", "仅开发测试替身；不会执行真实安装。"),
    "exit_auto_unavailable": ("Update-on-exit is not available; only download and confirm is supported.", "退出时自动更新不可用；仅支持下载后确认安装。"),
    "saved_policy_corrupt": ("Saved update preferences were invalid; fallback is manual offline until confirmed in Preferences.", "已保存的更新偏好无效；在首选项确认前回退为仅手动且未授权联网。"),
    "saved_policy_unsupported_schema": ("Saved update preferences use an unsupported schema; network is disabled until confirmed in Preferences.", "已保存的更新偏好版本不受支持；在首选项确认前禁用联网。"),
    "policy_not_persisted": ("Update preferences could not be saved; automatic update activity is paused this session. Confirm in Preferences.", "更新偏好未能写入；本次会话暂停自动更新活动，请在首选项确认。"),
    "handoff_rejected": ("The installer handoff was rejected; automatic update activity is paused this session. Confirm in Preferences.", "安装器交接被拒绝；本次会话暂停自动更新活动，请在首选项确认。"),
    "network_off_demoted": ("Network was disabled; the mode was lowered to manual offline.", "联网已关闭；模式已降为仅手动且未授权联网。"),
    "manual_check_consent_required": ("Network consent is required before checking a remote source.", "检查远程源前需要明确授权联网。"),
    "manual_check_authorized": ("Network is authorised for this manual check.", "本次手动检查已获联网授权。"),
    "manual_check_local": ("Local trusted source check needs no network.", "本地受信任目录检查无需联网。"),
    "offline_mode": ("Offline mode: no automatic network access.", "完全离线模式：不自动联网。"),
    "already_checked_this_session": ("The startup check was already handled once in this process.", "本进程已处理过一次启动检查。"),
    "manual_mode": ("Manual mode does not check automatically at startup.", "手动档不会在启动时自动检查。"),
    "network_not_authorized": ("Network access is not authorised.", "未授权联网。"),
    "not_gui_process": ("Automatic update activity is disabled for CLI/self-check/helper processes.", "CLI、自检或交接辅助进程不执行自动更新活动。"),
    "auto_download_not_allowed": ("This mode does not download automatically.", "当前档位不自动下载。"),
    "deferred_recording": ("Auto-download is deferred while recording; it resumes after recording stops.", "正在录制，自动下载已推迟；录制结束后再继续。"),
    "deferred_high_load": ("Auto-download is deferred during high-load acquisition; capture is never stopped for bandwidth.", "高负载采集期间推迟自动下载；不会为带宽停止采集。"),
    "auto_download_allowed": ("Auto-download is allowed.", "允许自动下载。"),
    "exit_auto_skipped_this_time": ("Update-on-exit was skipped for this exit and the pending plan was revoked.", "本次退出已跳过自动更新，待安装计划已撤销。"),
    "exit_prompt_not_seen": ("The user could not see the exit update notice; the pending plan is kept for a later normal exit.", "用户没有机会看到退出更新提示；保留待安装状态供下次正常退出。"),
    "exit_cancelled": ("Exit was cancelled; no automatic install was started.", "退出被取消，未启动自动安装。"),
    "not_normal_user_exit": ("Not a normal user-initiated exit; automatic install is not allowed.", "不是用户主动正常退出，不允许自动安装。"),
    "exit_busy_or_unknown": ("Capture, recording, firmware, save, settings, other-instance or instance state blocked the exit update; this exit plan was revoked.", "采集、录制、固件、保存、设置、其他实例或实例状态阻止了退出更新；本次计划已撤销。"),
    "exit_plan_unavailable": ("No current pending install plan; nothing was installed.", "没有当前待安装计划，未执行安装。"),
    "exit_auto_unavailable_plan": ("Update-on-exit is unavailable for this build/source/channel; the pending plan was revoked.", "当前构建/来源/通道不支持退出自动安装；待安装计划已撤销。"),
    "exit_auto_not_authorized": ("Update-on-exit is not authorised by the current policy; the pending plan was revoked.", "当前策略未授权退出自动安装；待安装计划已撤销。"),
    "exit_auto_already_consumed": ("This update was already handed to update-on-exit once; a second execution is refused.", "本次更新已提交过一次退出自动安装；拒绝重复执行。"),
    "exit_auto_allowed": ("All conditions are met; the pending plan may be handed to the update-on-exit backend once.", "条件满足；可将待安装计划一次性交给退出自动安装后端。"),
    "policy_applied": ("Update preferences saved and effective.", "更新偏好已保存并生效。"),
    "policy_not_persisted_applied_safer_in_session": ("Could not save preferences; the safer target is applied for this session only. Confirm in Preferences.", "更新偏好未能写入；本次会话按更安全的设置运行。请在首选项确认。"),
    "unchanged": ("Policy unchanged.", "策略未变化。"),
}


def _reason(code: str) -> tuple[str, str, str]:
    en, zh = _REASONS.get(code, ("No detail available.", "暂无说明。"))
    return code, en, zh


# ---------------------------------------------------------------------------
# Main policy object | ZH: 更新策略控制器
# ---------------------------------------------------------------------------
class UpdatePolicy:
    """ZH: 软件更新偏好的唯一权威控制器：加载/迁移/消费交接/实际生效策略/令牌与计划失效/退出自动判定。
    EN: Single authoritative controller for software-update preferences: load/migrate/consume handoff, effective policy, token and plan invalidation, and update-on-exit decisions."""

    def __init__(self, backend: Any = None, *, runtime: Optional[RuntimeContext] = None, data_dir: Any = None,
                 app_version: Optional[str] = None, validated_versions: Optional[Iterable[str]] = None,
                 exit_auto_backend: Any = None, dev_override: bool = False,
                 handoff_ttl: int = HANDOFF_TTL_SECONDS, future_skew: int = HANDOFF_FUTURE_SKEW_SECONDS,
                 now_fn: Optional[Callable[[], float]] = None):
        self.backend = _coerce_backend(backend)
        self.runtime = runtime or RuntimeContext()
        self.data_dir = Path(data_dir) if data_dir is not None else default_app_data_dir()
        self.app_version = str(app_version or _default_app_version())
        self.validated_versions = frozenset(str(v) for v in (validated_versions if validated_versions is not None else EXIT_AUTO_VALIDATED_VERSIONS))
        self.exit_auto_backend = exit_auto_backend
        self.dev_override = bool(dev_override)
        self.handoff_ttl = max(0, int(handoff_ttl))
        self.future_skew = max(0, int(future_skew))
        self.now_fn = now_fn or time.time
        self._lock = threading.RLock()
        self.snapshot = PolicySnapshot()
        self._generation = 0
        self._bootstrapped = False
        self._suppress_auto = False
        self._suppress_reason = ""
        self._needs_confirmation = False
        self._bootstrap_result: Optional[BootstrapResult] = None
        self._state = _PolicyState()

    # ---- low-level settings helpers -------------------------------------
    def _now_utc(self) -> str:
        return _utc_text(_epoch_to_utc(self.now_fn()))

    def _read(self, key: str, default: Any = "") -> Any:
        try:
            return self.backend.read(key, default)
        except Exception:
            return default

    def _contains(self, key: str) -> bool:
        try:
            return bool(self.backend.contains(key))
        except Exception:
            return False

    def _current_channel_source(self) -> tuple[str, str]:
        channel = str(self._read("software_updates/channel", "stable") or "stable").strip().lower()
        if channel not in ("stable", "beta"):
            channel = "beta"  # unknown channel is treated as unsupported for exit auto
        mode = str(self._read("software_updates/source_mode", "") or "").strip().lower()
        if mode in ("official", "custom"):
            source_mode = mode
        elif self._contains("software_updates/source"):
            source_mode = "custom"
        else:
            source_mode = "official"
        return channel, source_mode

    # ---- capability -------------------------------------------------------
    def exit_auto_capability(self) -> ExitAutoCapability:
        with self._lock:
            return self._exit_auto_capability_locked()

    def _exit_auto_capability_locked(self) -> ExitAutoCapability:
        channel, source_mode = self._current_channel_source()
        return resolve_exit_auto_capability(
            self.runtime, backend=self.exit_auto_backend, validated_versions=self.validated_versions,
            dev_override=self.dev_override, app_version=self.app_version, channel=channel, source_mode=source_mode)

    # ---- loading / migration ---------------------------------------------
    def _load_policy(self) -> _LoadedPolicy:
        has_mode = self._contains(SETTING_MODE)
        has_allow = self._contains(SETTING_ALLOW_NETWORK)
        raw_mode = str(self._read(SETTING_MODE, "") or "").strip()
        raw_schema = str(self._read(SETTING_POLICY_SCHEMA, "") or "").strip()
        raw_allow = self._read(SETTING_ALLOW_NETWORK, "")
        raw_updated = str(self._read(SETTING_POLICY_UPDATED, "") or "").strip()
        updated = raw_updated if _is_utc(raw_updated) else ""
        now_iso = self._now_utc()
        safe_offline = PolicySnapshot(mode=MODE_MANUAL, allow_network=False, updated_utc=now_iso, migrated_from="repaired_corrupt")

        def problem(issue: str, snapshot: PolicySnapshot, *, should_persist: bool = True,
                    persist_network_only: str = "", saved_updated: str = "") -> _LoadedPolicy:
            return _LoadedPolicy(snapshot=snapshot, should_persist=should_persist, persisted=False,
                                 persist_network_only=persist_network_only, saved_updated_utc=saved_updated,
                                 issue=issue, needs_confirmation=True)

        # ZH: 未知 schema 优先识别，不覆盖未来版本的 mode/schema，只把联网授权降为 0。
        # EN: Detect an unsupported schema first; never overwrite a future mode/schema, only lower network consent to 0.
        if (has_mode or has_allow or raw_schema) and raw_schema and raw_schema != str(POLICY_SCHEMA):
            snap = replace(safe_offline, issue="saved_policy_unsupported_schema", needs_confirmation=True,
                           migrated_from="repaired_unsupported_schema")
            return problem("saved_policy_unsupported_schema", snap, should_persist=False, persist_network_only="0",
                           saved_updated=updated)

        # ZH: 旧版迁移：只有 allow_network，没有 mode。 EN: Legacy migration: only allow_network exists, with no mode.
        if (not has_mode) and has_allow:
            parsed = _parse_bool(raw_allow)
            if parsed is True:
                snap = PolicySnapshot(mode=MODE_CHECK_STARTUP, allow_network=True, updated_utc=now_iso,
                                      migrated_from="legacy_authorized")
                return _LoadedPolicy(snapshot=snap, should_persist=True, persisted=False, saved_updated_utc=updated)
            if parsed is False or (parsed is None and str(raw_allow or "").strip() == ""):
                snap = PolicySnapshot(mode=MODE_MANUAL, allow_network=False, updated_utc=now_iso,
                                      migrated_from="legacy_unauthorized")
                return _LoadedPolicy(snapshot=snap, should_persist=True, persisted=False, saved_updated_utc=updated)
            snap = PolicySnapshot(mode=MODE_MANUAL, allow_network=False, updated_utc=now_iso,
                                  migrated_from="legacy_invalid", needs_confirmation=True, issue="legacy_value_invalid")
            return problem("legacy_value_invalid", snap, should_persist=True, saved_updated=updated)

        # ZH: 全新安装（无 mode/allow 且无 schema）。 EN: Fresh install (no mode/allow and no schema).
        if (not has_mode) and (not has_allow):
            if raw_schema == str(POLICY_SCHEMA):
                snap = replace(safe_offline, issue="saved_policy_partial", needs_confirmation=True)
                return problem("saved_policy_partial", snap, should_persist=True)
            snap = PolicySnapshot(mode=MODE_MANUAL, allow_network=False, updated_utc=now_iso, migrated_from="fresh_default")
            return _LoadedPolicy(snapshot=snap, should_persist=True, persisted=False)

        # ZH: 以下为存在 mode 的配置；schema 必须为 1，否则按损坏/部分写入 fail-closed。
        # EN: From here mode exists; schema must be 1, otherwise treat as corrupt/partial and fail closed.
        mode = raw_mode if raw_mode in MODES else ""
        allow = _parse_bool(raw_allow) if has_allow else None
        if raw_schema != str(POLICY_SCHEMA):
            issue = "saved_policy_partial" if raw_schema == "" else "saved_policy_corrupt"
            snap = replace(safe_offline, issue=issue, needs_confirmation=True)
            return problem(issue, snap, should_persist=True, saved_updated=updated)
        if not mode:
            snap = replace(safe_offline, issue="saved_policy_corrupt", needs_confirmation=True)
            return problem("saved_policy_corrupt", snap, should_persist=True, saved_updated=updated)
        if mode == MODE_MANUAL:
            if allow is None:
                if has_allow:
                    snap = replace(safe_offline, issue="saved_policy_corrupt", needs_confirmation=True)
                    return problem("saved_policy_corrupt", snap, should_persist=True, saved_updated=updated)
                snap = PolicySnapshot(mode=MODE_MANUAL, allow_network=False, updated_utc=updated or now_iso, migrated_from="stored")
                return _LoadedPolicy(snapshot=snap, should_persist=True, persisted=False, saved_updated_utc=updated)
            snap = PolicySnapshot(mode=MODE_MANUAL, allow_network=bool(allow), updated_utc=updated or now_iso, migrated_from="stored")
            return _LoadedPolicy(snapshot=snap, should_persist=(updated == ""), persisted=(updated != ""), saved_updated_utc=updated)
        # ZH: 自动档必须 allow_network=true；false 时按“关闭联网即降档”处理为 manual 离线。
        # EN: Automatic modes require allow_network=true; false is treated as network-off demotion to manual offline.
        if allow is not True:
            if allow is False:
                snap = PolicySnapshot(mode=MODE_MANUAL, allow_network=False, updated_utc=now_iso, migrated_from="network_off_demoted")
                return _LoadedPolicy(snapshot=snap, should_persist=True, persisted=False, saved_updated_utc=updated,
                                     issue="network_off_demoted")
            snap = replace(safe_offline, issue="saved_policy_corrupt", needs_confirmation=True, migrated_from="repaired_corrupt")
            return problem("saved_policy_corrupt", snap, should_persist=True, saved_updated=updated)
        snap = PolicySnapshot(mode=mode, allow_network=True, updated_utc=updated or now_iso, migrated_from="stored")
        return _LoadedPolicy(snapshot=snap, should_persist=(updated == ""), persisted=(updated != ""), saved_updated_utc=updated)

    # ---- persistence ------------------------------------------------------
    def _persist_snapshot(self, snapshot: PolicySnapshot) -> tuple[bool, str]:
        mapping: dict[str, str] = {}
        # ZH: 关闭联网时先写 0，再写 mode/schema，最后写时间；开启联网时先写 mode/schema，再写 1，避免半写入扩大授权。
        # EN: When disabling network write 0 first, then mode/schema, then time; when enabling write mode/schema first and 1 last so a partial write never expands authorisation.
        if not snapshot.allow_network:
            mapping[SETTING_ALLOW_NETWORK] = "0"
        mapping[SETTING_MODE] = snapshot.mode
        mapping[SETTING_POLICY_SCHEMA] = str(POLICY_SCHEMA)
        if snapshot.allow_network:
            mapping[SETTING_ALLOW_NETWORK] = "1"
        mapping[SETTING_POLICY_UPDATED] = snapshot.updated_utc or self._now_utc()
        try:
            ok, err = self.backend.write_batch(mapping)
        except Exception as exc:
            return False, "write_failed:" + type(exc).__name__
        return bool(ok), str(err or "")

    def _persist_network_off_only(self) -> tuple[bool, str]:
        try:
            ok, err = self.backend.write_batch({SETTING_ALLOW_NETWORK: "0"})
        except Exception as exc:
            return False, "write_failed:" + type(exc).__name__
        return bool(ok), str(err or "")

    # ---- cross-process bootstrap lock ------------------------------------
    # ZH: 安装器交接的 claim/写偏好/默认迁移在跨进程锁内串行，避免两进程同时启动时旧默认覆盖胜者或 Windows 重命名竞争。
    # EN: Handoff claim, preference write and default migration are serialised under a cross-process lock so two processes starting together cannot overwrite the winner with stale defaults or hit Windows rename races.
    def _bootstrap_lock_path(self) -> Path:
        return self.data_dir / BOOTSTRAP_LOCK_NAME

    def _read_bootstrap_lock(self) -> Optional[dict]:
        try:
            doc = json.loads(self._bootstrap_lock_path().read_text(encoding="utf-8-sig"))
            return doc if isinstance(doc, dict) else None
        except Exception:
            return None

    def _bootstrap_lock_expired(self, doc: Optional[dict], now: float) -> bool:
        if doc is None:
            return True
        created = _parse_utc(doc.get("created_utc"))
        if created is None:
            return True
        return (now - created.timestamp()) > BOOTSTRAP_LOCK_TTL_SECONDS

    def _reclaim_bootstrap_lock(self, expected_nonce: str) -> None:
        path = self._bootstrap_lock_path()
        stale = path.with_name(path.name + ".stale." + secrets.token_hex(6))
        try:
            os.rename(str(path), str(stale))
        except OSError:
            return
        moved = None
        try:
            moved = json.loads(stale.read_text(encoding="utf-8-sig"))
        except Exception:
            moved = None
        # ZH: 若误移了另一进程刚创建的新锁，尽量放回。 EN: If a newly created lock from another process was moved, put it back when possible.
        if isinstance(moved, dict) and moved.get("nonce") != expected_nonce and not self._bootstrap_lock_expired(moved, float(self.now_fn())):
            try:
                if not path.exists():
                    os.replace(str(stale), str(path))
                    return
            except OSError:
                pass
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pass

    def _acquire_bootstrap_lock(self, nonce: str) -> bool:
        """ZH: 获取每用户 bootstrap 锁；等待胜者完成并释放（有界）。无法创建锁且存在交接/claim 时返回 False，由调用方 fail-closed。
        EN: Acquire the per-user bootstrap lock, waiting a bounded time for a winner to finish and release it. If the lock cannot be created while a handoff/claim exists, returns False so callers fail closed."""
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return not ((self.data_dir / HANDOFF_NAME).exists() or self._claims_exist())
        path = self._bootstrap_lock_path()
        deadline = time.monotonic() + BOOTSTRAP_LOCK_WAIT_SECONDS
        payload = json.dumps({"schema": 1, "kind": BOOTSTRAP_LOCK_KIND, "pid": os.getpid(), "nonce": nonce,
                              "created_utc": self._now_utc()}, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        while True:
            try:
                fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
                try:
                    os.write(fd, payload)
                    try:
                        os.fsync(fd)
                    except OSError:
                        pass
                finally:
                    os.close(fd)
                return True
            except FileExistsError:
                holder = self._read_bootstrap_lock()
                if self._bootstrap_lock_expired(holder, float(self.now_fn())):
                    self._reclaim_bootstrap_lock(str((holder or {}).get("nonce") or ""))
                    continue
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.02)
            except OSError:
                return not ((self.data_dir / HANDOFF_NAME).exists() or self._claims_exist())

    def _release_bootstrap_lock(self, nonce: str) -> None:
        holder = self._read_bootstrap_lock()
        if holder is not None and str(holder.get("nonce") or "") != str(nonce):
            return
        try:
            self._bootstrap_lock_path().unlink(missing_ok=True)
        except OSError:
            pass

    # ---- handoff claim / validation ---------------------------------------
    def _handoff_eligibility(self) -> tuple[bool, str]:
        return self.runtime.handoff_eligibility()

    def _handoff_reject(self, status: str, *, detail: str = "", created: str = "", requested_mode: str = "",
                        allow_network: bool = False, claimed: bool = False, needs_confirmation: bool = True,
                        suppress: bool = True) -> HandoffResult:
        return HandoffResult(status=status, applied=False, claimed=claimed, requested_mode=requested_mode,
                             allow_network=allow_network, needs_user_confirmation=bool(needs_confirmation),
                             suppress_auto_network=bool(suppress), created_utc=created, detail=detail,
                             reason_en="Handoff rejected (%s): %s" % (status, detail),
                             reason_zh="安装器交接被拒绝（%s）：%s" % (status, detail))

    def _claim_handoff(self) -> tuple[Optional[Path], Optional[HandoffResult]]:
        path = self.data_dir / HANDOFF_NAME
        try:
            if not path.exists():
                if self._claims_exist():
                    return None, HandoffResult(status="no_handoff", raced=True,
                                               detail="another process is consuming the handoff",
                                               reason_en="Another process is consuming the handoff.",
                                               reason_zh="另一进程正在消费交接文件。")
                return None, HandoffResult(status="no_handoff", reason_en="No installer handoff file is present.",
                                           reason_zh="没有安装器交接文件。")
            if not path.is_file():
                return None, self._handoff_reject("corrupt", detail="handoff path is not a regular file")
        except OSError as exc:
            return None, self._handoff_reject("claim_denied", detail=type(exc).__name__)
        claim_name = CLAIM_PREFIX + str(os.getpid()) + "." + secrets.token_hex(8) + CLAIM_SUFFIX
        claim_path = path.with_name(claim_name)
        try:
            os.rename(str(path), str(claim_path))
            return claim_path, None
        except FileNotFoundError:
            # ZH: 另一进程已先 claim/消费，或文件刚被移除 → 不重复消费。
            # EN: Another process claimed/consumed it first or the file just disappeared -> never double-consume.
            return None, HandoffResult(status="no_handoff", raced=True, detail="handoff claimed by another process",
                                       reason_en="Handoff was already claimed or removed.",
                                       reason_zh="交接文件已被其他进程领取或移除。")
        except PermissionError as exc:
            return None, self._handoff_reject("claim_denied", detail=type(exc).__name__)
        except OSError as exc:
            return None, self._handoff_reject("claim_denied", detail=type(exc).__name__)

    def _discard_claim(self, claim_path: Optional[Path]) -> None:
        if claim_path is None:
            return
        try:
            claim_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _claims_exist(self) -> bool:
        """ZH: 是否仍有其他进程的 handoff claim 文件。 EN: Whether handoff claim files from another process still exist."""
        try:
            return any(self.data_dir.glob(CLAIM_PREFIX + "*" + CLAIM_SUFFIX))
        except OSError:
            return False

    def _recover_orphan_claims(self) -> bool:
        """ZH: 仅在持有 bootstrap 锁时调用：若源交接不存在但遗留 claim（上次进程在 claim 后、写偏好前崩溃），把最新 claim 原样放回源路径重新校验消费；多余 claim 删除。已保存偏好更新时仍会被 older-than-saved 拒绝，不会回滚。
        EN: Called only while holding the bootstrap lock: if the source handoff is absent but claims remain (a previous process crashed after claiming and before persisting), move the newest claim back to the source path for normal validation/consumption and remove extra claims. Newer saved preferences still win through the older-than-saved check, so nothing rolls back."""
        try:
            claims = sorted(self.data_dir.glob(CLAIM_PREFIX + "*" + CLAIM_SUFFIX), key=lambda x: x.stat().st_mtime)
        except OSError:
            return False
        if not claims:
            return False
        source = self.data_dir / HANDOFF_NAME
        if source.exists():
            return False
        keep = claims[-1]
        try:
            os.replace(str(keep), str(source))
        except OSError:
            return False
        for extra in claims[:-1]:
            try:
                extra.unlink(missing_ok=True)
            except OSError:
                pass
        return True

    def _wait_for_claims_settled(self, timeout: float = 3.0, interval: float = 0.02) -> bool:
        """ZH: 竞争失败方等待胜者完成“写偏好→删除 claim”；有界等待，超时 fail-closed。 EN: A race loser waits for the winner to finish preference write then claim removal; bounded wait, fail closed on timeout."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            if not self._claims_exist():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(interval)

    def _evaluate_handoff(self, claim_path: Path, loaded: _LoadedPolicy) -> tuple[Optional[HandoffResult], Optional[dict]]:
        try:
            raw = claim_path.read_bytes()
        except OSError as exc:
            return self._handoff_reject("unreadable", detail=type(exc).__name__, claimed=True), None
        doc, err, detail = validate_handoff_doc(raw)
        if doc is None or err:
            return self._handoff_reject(err or "corrupt", detail=detail, claimed=True), None
        requested_mode = str(doc["mode"])
        allow = bool(doc["allow_network"])
        created = str(doc["created_utc"])
        created_dt = _parse_utc(created)
        now_dt = _epoch_to_utc(self.now_fn())
        # ZH: 未来时间超过容许偏差视为异常，不应用。 EN: A future timestamp beyond skew is anomalous and never applied.
        if created_dt is None or (created_dt - now_dt).total_seconds() > self.future_skew:
            return self._handoff_reject("future_dated", detail="created_utc is in the future", created=created,
                                        requested_mode=requested_mode, allow_network=allow, claimed=True), None
        # ZH: 已保存偏好比交接文件更新 → 旧文件不得回滚新偏好。 EN: Saved preferences newer than the handoff -> an old file must not roll them back.
        if loaded.persisted and loaded.saved_updated_utc and created < loaded.saved_updated_utc:
            return self._handoff_reject("older_than_saved_preferences",
                                        detail="saved preferences are newer than the handoff", created=created,
                                        requested_mode=requested_mode, allow_network=allow, claimed=True,
                                        needs_confirmation=False, suppress=False), None
        # ZH: 已保存偏好来自未知新版本 schema → 不覆盖，交接拒绝并保持未联网。 EN: Saved preferences come from an unknown newer schema -> do not overwrite; reject and stay offline.
        if loaded.issue == "saved_policy_unsupported_schema":
            return self._handoff_reject("saved_policy_unknown_schema",
                                        detail="saved preferences use an unsupported schema", created=created,
                                        requested_mode=requested_mode, allow_network=allow, claimed=True), None
        if self.handoff_ttl and (now_dt - created_dt).total_seconds() > self.handoff_ttl:
            return self._handoff_reject("stale", detail="handoff is older than the allowed window", created=created,
                                        requested_mode=requested_mode, allow_network=allow, claimed=True), None
        return None, doc

    # ---- bootstrap --------------------------------------------------------
    def bootstrap(self) -> BootstrapResult:
        """ZH: 在跨进程 bootstrap 锁内完成迁移/交接消费/默认持久化；锁仅保护本模块权威状态，不保护其他设置键。 EN: Runs migration/handoff consumption/default persistence under a cross-process bootstrap lock; the lock protects this module's authoritative keys only."""
        with self._lock:
            nonce = secrets.token_hex(10)
            lock_ok = self._acquire_bootstrap_lock(nonce)
            try:
                return self._bootstrap_inner(lock_ok)
            finally:
                self._release_bootstrap_lock(nonce)

    def _bootstrap_inner(self, lock_ok: bool = True) -> BootstrapResult:
        """ZH: 在创建更新服务、发起联网或排队启动检查之前调用：迁移旧配置、原子消费安装器交接、落地安全默认值并返回实际生效策略。
        EN: Call before creating the update service, issuing network requests or queueing startup checks: migrates legacy settings, atomically consumes the installer handoff, lands safe defaults and returns the effective policy."""
        with self._lock:
            self._suppress_auto = False
            self._suppress_reason = ""
            self._needs_confirmation = False
            self._startup_claimed = False
            loaded = self._load_policy()
            snapshot = loaded.snapshot
            now_iso = self._now_utc()
            handoff = HandoffResult(status="no_handoff", reason_en="No installer handoff file is present.",
                                    reason_zh="没有安装器交接文件。")
            handoff_applied = False
            persisted = True
            persist_error = ""
            changed = False
            eligible, why = self._handoff_eligibility()
            handoff_file = self.data_dir / HANDOFF_NAME
            claim_path: Optional[Path] = None
            raced_unsettled = False
            handoff_pending_other = False
            if lock_ok:
                # ZH: 持锁时发现的遗留 claim 只可能来自已崩溃进程，安全放回源路径走正常校验。
                # EN: A claim found while holding the lock can only come from a crashed process; safely move it back to the source path for normal validation.
                self._recover_orphan_claims()
            if not lock_ok:
                try:
                    pending = handoff_file.is_file() or self._claims_exist()
                except OSError:
                    pending = True
                if pending:
                    # ZH: 锁未取得且有交接/claim → 另一进程正在消费；不消费、不写默认，本轮暂停自动联网。
                    # EN: Lock not acquired while a handoff/claim exists -> another process is consuming it; do not consume or write defaults and pause auto network this launch.
                    handoff = HandoffResult(status="handoff_in_progress", needs_user_confirmation=True, suppress_auto_network=True,
                                            reason_en="Another process is applying the update handoff; retry after it finishes.",
                                            reason_zh="另一进程正在应用更新偏好交接；请待其完成后再试。")
                    raced_unsettled = True
                    changed = True
                    self._suppress("handoff_in_progress")
                    self._needs_confirmation = True
                eligible = False
            if not eligible:
                try:
                    exists = handoff_file.is_file()
                except OSError:
                    exists = False
                if exists and not raced_unsettled:
                    handoff_pending_other = True
                    handoff = HandoffResult(status=why, reason_en="Handoff left untouched for the intended installed GUI instance.",
                                            reason_zh="交接文件已保留给目标安装版 GUI 实例，未消费。")
            else:
                claim_path, early = self._claim_handoff()
                if early is not None:
                    handoff = early
                    if early.raced:
                        # ZH: 另一进程正在/刚刚消费交接：等其写完偏好并移除 claim，再重读权威状态，绝不用旧默认覆盖胜者。
                        # EN: Another process is/was consuming the handoff: wait for its preference write and claim removal, then re-read the authoritative state so stale defaults never overwrite the winner.
                        if self._wait_for_claims_settled():
                            reloaded = self._load_policy()
                            loaded = reloaded
                            snapshot = reloaded.snapshot
                        else:
                            raced_unsettled = True
                            self._suppress("handoff_in_progress")
                            self._needs_confirmation = True
                            changed = True
                    elif early.status != "no_handoff":
                        changed = True
                        if early.suppress_auto_network:
                            self._suppress("handoff_" + early.status)
                        if early.needs_user_confirmation:
                            self._needs_confirmation = True
                elif claim_path is not None:
                    rejected, doc = self._evaluate_handoff(claim_path, loaded)
                    if rejected is not None or doc is None:
                        handoff = rejected or self._handoff_reject("corrupt", detail="handoff validation failed", claimed=True)
                        self._discard_claim(claim_path)
                        changed = True
                        if handoff.suppress_auto_network:
                            self._suppress("handoff_" + handoff.status)
                        if handoff.needs_user_confirmation:
                            self._needs_confirmation = True
                    else:
                        requested_mode = str(doc["mode"])
                        allow = bool(doc["allow_network"])
                        created = str(doc["created_utc"])
                        target_mode = requested_mode
                        downgraded = False
                        if target_mode == MODE_UPDATE_ON_EXIT and not self._exit_auto_capability_locked().available:
                            target_mode = MODE_DOWNLOAD_ASK
                            allow = True
                            downgraded = True
                        target = PolicySnapshot(mode=target_mode, allow_network=allow, schema=POLICY_SCHEMA,
                                                updated_utc=created, migrated_from="handoff")
                        ok, err = self._persist_snapshot(target)
                        if ok:
                            snapshot = target
                            handoff_applied = True
                            changed = True
                            persisted = True
                            self._discard_claim(claim_path)
                            reason_en = ("Installer handoff applied; update-on-exit is unavailable on this build and falls back to download-and-ask."
                                         if downgraded else "Installer handoff applied.")
                            reason_zh = ("已应用安装器交接；当前构建不支持退出自动安装，已回退为自动下载、安装前询问。"
                                         if downgraded else "已应用安装器交接。")
                            handoff = HandoffResult(status="applied", applied=True, claimed=True, mode=target_mode,
                                                    requested_mode=requested_mode, allow_network=allow, downgraded=downgraded,
                                                    created_utc=created, detail=reason_en, reason_en=reason_en, reason_zh=reason_zh)
                        else:
                            persist_error = err or "write_failed"
                            persisted = False
                            self._discard_claim(claim_path)
                            handoff = HandoffResult(status="settings_write_failed", applied=False, claimed=True,
                                                    mode="", requested_mode=requested_mode, allow_network=allow,
                                                    created_utc=created, detail=err or "write_failed",
                                                    needs_user_confirmation=True, suppress_auto_network=True,
                                                    reason_en="Could not persist the installer handoff; it was discarded and automatic network activity is paused this launch. Confirm in Preferences.",
                                                    reason_zh="无法保存安装器交接；已丢弃该文件并暂停本轮自动联网。请在首选项确认更新设置。")
                            self._suppress("handoff_settings_write_failed")
                            self._needs_confirmation = True
                            changed = True
            if (not handoff_applied) and (not raced_unsettled):
                # ZH: 写默认/迁移前再读一次权威状态；若另一进程已完成交接或迁移，直接采用而不回写旧默认。
                # EN: Re-read authoritative state before writing defaults/migrations; if another process already finished its handoff or migration, adopt it instead of rolling back with stale defaults.
                if loaded.should_persist or loaded.issue == "saved_policy_unsupported_schema":
                    reloaded = self._load_policy()
                    if reloaded.persisted or reloaded.issue == "saved_policy_unsupported_schema":
                        if (reloaded.snapshot.mode, reloaded.snapshot.allow_network, reloaded.issue) != (loaded.snapshot.mode, loaded.snapshot.allow_network, loaded.issue):
                            loaded = reloaded
                            snapshot = reloaded.snapshot
                if handoff_pending_other and (not loaded.persisted) and loaded.issue != "saved_policy_unsupported_schema":
                    # ZH: 非目标运行实例看到待消费交接时不写默认/迁移，避免覆盖目标安装版即将应用的选择。
                    # EN: A non-target runtime must not write defaults/migrations while a handoff awaits the intended installed app.
                    persisted = False
                elif loaded.issue == "saved_policy_unsupported_schema":
                    ok, err = self._persist_network_off_only()
                    snapshot = replace(loaded.snapshot, mode=MODE_MANUAL, allow_network=False,
                                       needs_confirmation=True, issue="saved_policy_unsupported_schema")
                    persisted = False
                    if not ok:
                        persist_error = err or "write_failed"
                    self._needs_confirmation = True
                    self._suppress("saved_policy_unsupported_schema")
                    changed = True
                elif snapshot.mode == MODE_UPDATE_ON_EXIT and not self._exit_auto_capability_locked().available:
                    was_valid = loaded.persisted
                    target = replace(snapshot, mode=MODE_DOWNLOAD_ASK, allow_network=True,
                                     updated_utc=snapshot.updated_utc or now_iso, migrated_from="exit_auto_downgrade",
                                     needs_confirmation=False, issue="")
                    ok, err = self._persist_snapshot(target)
                    snapshot = target
                    if ok:
                        persisted = True
                        changed = True
                        if was_valid:
                            self._needs_confirmation = False
                    else:
                        persist_error = err or "write_failed"
                        persisted = False
                        self._needs_confirmation = True
                        self._suppress("policy_not_persisted")
                    if loaded.needs_confirmation:
                        self._needs_confirmation = True
                elif loaded.should_persist:
                    ok, err = self._persist_snapshot(snapshot)
                    if ok:
                        persisted = True
                        changed = True
                    else:
                        persist_error = err or "write_failed"
                        persisted = False
                        self._suppress("policy_not_persisted")
                    if loaded.needs_confirmation:
                        self._needs_confirmation = True
                        snapshot = replace(snapshot, needs_confirmation=True, issue=loaded.issue or snapshot.issue)
                elif loaded.needs_confirmation:
                    self._needs_confirmation = True
                    persisted = False
                    snapshot = replace(snapshot, needs_confirmation=True)
                else:
                    persisted = bool(loaded.persisted)
                    if loaded.saved_updated_utc:
                        snapshot = replace(snapshot, updated_utc=loaded.saved_updated_utc)
            self.snapshot = snapshot
            self._generation = 1
            self._state = _PolicyState(generation=1)
            self._bootstrapped = True
            if snapshot.needs_confirmation or self._needs_confirmation:
                self._needs_confirmation = True
            eff = self._effective_locked()
            result = BootstrapResult(snapshot=self.snapshot, effective=eff, handoff=handoff, persisted=bool(persisted),
                                     persist_error=persist_error, changed=bool(changed),
                                     needs_confirmation=bool(self._needs_confirmation or self.snapshot.needs_confirmation),
                                     suppress_auto_network=bool(self._suppress_auto), generation=self._generation,
                                     migration=self.snapshot.migrated_from)
            self._bootstrap_result = result
            return result

    def _ensure_bootstrapped(self) -> None:
        if not self._bootstrapped:
            self.bootstrap()

    def _suppress(self, reason: str) -> None:
        self._suppress_auto = True
        self._suppress_reason = reason or "unsupported"

    # ---- effective policy -------------------------------------------------
    def _effective_locked(self) -> EffectivePolicy:
        snap = self.snapshot
        cap = self._exit_auto_capability_locked()
        mode = snap.mode
        allow = bool(snap.allow_network)
        fallback_from = ""
        if mode == MODE_UPDATE_ON_EXIT and not cap.available:
            mode = MODE_DOWNLOAD_ASK
            allow = True
            fallback_from = MODE_UPDATE_ON_EXIT
        startup_check = bool(allow and mode in AUTO_CHECK_MODES)
        auto_download = bool(allow and mode in AUTO_DOWNLOAD_MODES)
        exit_auto_install = bool(allow and mode == MODE_UPDATE_ON_EXIT and cap.available and not self.runtime.offline)
        network_available_now = bool(allow and not self.runtime.offline and not self._suppress_auto)
        startup_check_now = bool(startup_check and network_available_now and self.runtime.process_kind == PROCESS_GUI)
        manual_remote_requires_consent = bool(mode == MODE_MANUAL and not allow)
        # ZH: 原因优先级：需要确认/暂停自动联网 > 能力回退 > 各档位说明。
        # EN: Reason precedence: confirmation/paused auto network > capability fallback > per-mode description.
        if self._suppress_auto:
            code = self._suppress_reason or "handoff_rejected"
            if code.startswith("handoff_"):
                reason_code, reason_en, reason_zh = _reason("handoff_rejected")
                reason_en = reason_en + " (" + code + ")"
                reason_zh = reason_zh + "（" + code + "）"
            else:
                reason_code, reason_en, reason_zh = _reason(code)
        elif snap.issue in ("saved_policy_corrupt", "saved_policy_partial"):
            reason_code, reason_en, reason_zh = _reason("saved_policy_corrupt")
        elif snap.issue == "saved_policy_unsupported_schema":
            reason_code, reason_en, reason_zh = _reason("saved_policy_unsupported_schema")
        elif fallback_from == MODE_UPDATE_ON_EXIT:
            reason_code, reason_en, reason_zh = _reason("exit_auto_unavailable")
        elif mode == MODE_MANUAL:
            if allow:
                reason_code, reason_en, reason_zh = _reason("manual_online_only")
            elif snap.migrated_from == "legacy_unauthorized":
                reason_code, reason_en, reason_zh = _reason("legacy_unauthorized")
            elif snap.migrated_from == "legacy_invalid":
                reason_code, reason_en, reason_zh = _reason("saved_policy_corrupt")
            elif snap.migrated_from == "fresh_default":
                reason_code, reason_en, reason_zh = _reason("manual_default_offline")
            else:
                reason_code, reason_en, reason_zh = _reason("manual_offline")
        elif mode == MODE_CHECK_STARTUP:
            if snap.migrated_from == "legacy_authorized":
                reason_code, reason_en, reason_zh = _reason("legacy_authorized_to_startup")
            else:
                reason_code, reason_en, reason_zh = _reason("startup_check_authorized")
        elif mode == MODE_DOWNLOAD_ASK:
            reason_code, reason_en, reason_zh = _reason("auto_download_ask")
        else:
            reason_code, reason_en, reason_zh = _reason("exit_auto_validated" if cap.enabled_by == "validated_build" else "exit_auto_dev_double")
        return EffectivePolicy(requested_mode=snap.mode, mode=mode, allow_network=allow, startup_check=startup_check,
                               auto_download=auto_download, install_prompt=True,
                               exit_auto_requested=(snap.mode == MODE_UPDATE_ON_EXIT),
                               exit_auto_install=exit_auto_install, exit_auto_capability=cap,
                               fallback_from=fallback_from, reason_code=reason_code, reason_en=reason_en,
                               reason_zh=reason_zh,
                               shows_manual_offline_badge=bool(mode == MODE_MANUAL and not allow),
                               needs_confirmation=bool(self._needs_confirmation or snap.needs_confirmation),
                               runtime_offline=self.runtime.offline, network_available_now=network_available_now,
                               startup_check_now=startup_check_now,
                               manual_remote_requires_consent=manual_remote_requires_consent,
                               generation=self._generation)

    def effective(self) -> EffectivePolicy:
        with self._lock:
            self._ensure_bootstrapped()
            return self._effective_locked()

    def summary(self) -> PolicySummary:
        with self._lock:
            self._ensure_bootstrapped()
            eff = self._effective_locked()
            labels = MODE_LABELS.get(eff.mode, {"zh": eff.mode, "en": eff.mode})
            plan = self._state.plan
            return PolicySummary(
                mode=eff.mode, requested_mode=eff.requested_mode, allow_network=eff.allow_network,
                mode_zh=labels["zh"], mode_en=labels["en"], reason_code=eff.reason_code,
                reason_zh=eff.reason_zh, reason_en=eff.reason_en, startup_check=eff.startup_check,
                auto_download=eff.auto_download, exit_auto_install=eff.exit_auto_install,
                exit_auto_available=eff.exit_auto_capability.available,
                exit_auto_reason_code=eff.exit_auto_capability.reason_code,
                exit_auto_reason_zh=eff.exit_auto_capability.reason_zh,
                exit_auto_reason_en=eff.exit_auto_capability.reason_en,
                needs_confirmation=eff.needs_confirmation,
                manual_remote_requires_consent=eff.manual_remote_requires_consent,
                generation=self._generation, pending_plan_version=(plan.version if plan else ""),
                pending_plan_exit_auto=bool(plan and plan.exit_auto_eligible), running_tasks=len(self._state.tasks),
                suppress_auto_network=self._suppress_auto, offline=self.runtime.offline,
                badge_zh=(MANUAL_OFFLINE_BADGE_ZH if eff.shows_manual_offline_badge else ""),
                badge_en=(MANUAL_OFFLINE_BADGE_EN if eff.shows_manual_offline_badge else ""))

    def needs_confirmation(self) -> bool:
        with self._lock:
            return bool(self._needs_confirmation or self.snapshot.needs_confirmation)

    def generation(self) -> int:
        with self._lock:
            return self._generation

    def is_generation_current(self, generation: Any) -> bool:
        """ZH: 旧回调/旧下载/旧计划携带的 generation 是否仍有效。 EN: Whether a generation captured by an old callback/download/plan is still current."""
        with self._lock:
            return int(generation or 0) == self._generation

    # ---- startup / manual / auto-download decisions ----------------------
    def _startup_decision(self, mark: bool) -> StartupDecision:
        self._ensure_bootstrapped()
        already = bool(self._state.startup_claimed)
        if mark:
            self._state.startup_claimed = True
        eff = self._effective_locked()
        base = dict(mode=eff.mode, allow_network=eff.allow_network, generation=self._generation, already_checked_this_session=already)
        if already:
            code, en, zh = _reason("already_checked_this_session")
            return StartupDecision(allowed=False, should_check=False, reason_code=code, reason_en=en, reason_zh=zh, **base)
        if self.runtime.process_kind != PROCESS_GUI:
            code, en, zh = _reason("not_gui_process")
            return StartupDecision(allowed=False, should_check=False, reason_code=code, reason_en=en, reason_zh=zh, **base)
        if self.runtime.offline:
            code, en, zh = _reason("offline_mode")
            return StartupDecision(allowed=False, should_check=False, reason_code=code, reason_en=en, reason_zh=zh, **base)
        if self._suppress_auto:
            code = self._suppress_reason or "handoff_rejected"
            if code.startswith("handoff_"):
                code, en, zh = _reason("handoff_rejected")
                en = en + " (" + self._suppress_reason + ")"
                zh = zh + "（" + self._suppress_reason + "）"
            else:
                code, en, zh = _reason(code)
            return StartupDecision(allowed=False, should_check=False, reason_code=code, reason_en=en, reason_zh=zh, **base)
        if eff.mode == MODE_MANUAL:
            code, en, zh = _reason("manual_mode")
            return StartupDecision(allowed=False, should_check=False, reason_code=code, reason_en=en, reason_zh=zh, **base)
        if not eff.allow_network:
            code, en, zh = _reason("network_not_authorized")
            return StartupDecision(allowed=False, should_check=False, reason_code=code, reason_en=en, reason_zh=zh, **base)
        if not eff.startup_check_now:
            code, en, zh = _reason("network_not_authorized")
            return StartupDecision(allowed=False, should_check=False, reason_code=code, reason_en=en, reason_zh=zh, **base)
        code = "startup_check_authorized" if eff.mode == MODE_CHECK_STARTUP else "auto_download_ask"
        en = "One authorised startup check may run for this cold start."
        zh = "本次冷启动可执行一次已授权的启动检查。"
        return StartupDecision(allowed=True, should_check=True, reason_code=code, reason_en=en, reason_zh=zh, **base)

    def startup_plan(self) -> StartupDecision:
        """ZH: 预览本轮冷启动是否应检查（不占用本进程的一次检查名额）。 EN: Preview whether this cold start should check (does not consume the once-per-process slot)."""
        with self._lock:
            return self._startup_decision(mark=False)

    def claim_startup_check(self) -> StartupDecision:
        """ZH: 每个 GUI 进程只允许一次自动启动检查；首次调用即占用名额，未授权时也不会在本次进程内稍后自动补查。
        EN: Each GUI process permits one automatic startup check; the first call consumes the slot, so an unauthorised launch never starts an automatic check later in the same process."""
        with self._lock:
            return self._startup_decision(mark=True)

    def manual_check_plan(self, *, source: Optional[str] = None, source_is_remote: Optional[bool] = None) -> ManualCheckPlan:
        """ZH: 手动“立即检查”计划：HTTPS 源在未授权联网时需要先明确同意；本地受信任目录可离线检查；完全离线模式不访问远程。
        EN: Manual Check-now plan: an HTTPS source needs explicit consent when network is not authorised; a local trusted folder works offline; remote access is blocked in full offline mode."""
        with self._lock:
            self._ensure_bootstrapped()
            eff = self._effective_locked()
            remote = is_remote_source(source) if source is not None else bool(source_is_remote)
            if source is not None and str(source).strip().lower().startswith("http://"):
                return ManualCheckPlan(False, True, False, True, eff.mode, eff.allow_network, "insecure_source",
                                       "Plain HTTP sources are not allowed.", "不允许明文 HTTP 源。")
            if not remote:
                code, en, zh = _reason("manual_check_local")
                return ManualCheckPlan(True, False, False, False, eff.mode, eff.allow_network, code, en, zh)
            if self.runtime.offline:
                code, en, zh = _reason("offline_mode")
                return ManualCheckPlan(False, True, False, True, eff.mode, eff.allow_network, code, en, zh)
            if eff.allow_network:
                code, en, zh = _reason("manual_check_authorized")
                return ManualCheckPlan(True, True, False, True, eff.mode, eff.allow_network, code, en, zh)
            code, en, zh = _reason("manual_check_consent_required")
            return ManualCheckPlan(True, True, True, True, eff.mode, eff.allow_network, code, en, zh)

    def auto_download_plan(self, busy: Optional[CaptureBusyState] = None) -> AutoDownloadPlan:
        """ZH: 自动下载计划；录制或高负载采集时只推迟、不停止采集；恢复后再调用即可继续。 EN: Auto-download plan; recording or high-load acquisition only defers it and never stops capture; re-evaluate after recovery."""
        with self._lock:
            self._ensure_bootstrapped()
            eff = self._effective_locked()
            if self._suppress_auto:
                code, en, zh = _reason("handoff_rejected")
                return AutoDownloadPlan(False, False, eff.mode, self._generation, code, en, zh)
            if self.runtime.offline:
                code, en, zh = _reason("offline_mode")
                return AutoDownloadPlan(False, False, eff.mode, self._generation, code, en, zh)
            if eff.mode not in AUTO_DOWNLOAD_MODES:
                code, en, zh = _reason("auto_download_not_allowed")
                return AutoDownloadPlan(False, False, eff.mode, self._generation, code, en, zh)
            if not eff.allow_network:
                code, en, zh = _reason("network_not_authorized")
                return AutoDownloadPlan(False, False, eff.mode, self._generation, code, en, zh)
            if busy is not None:
                if busy.recording:
                    code, en, zh = _reason("deferred_recording")
                    return AutoDownloadPlan(False, True, eff.mode, self._generation, code, en, zh)
                if busy.high_load_acquisition:
                    code, en, zh = _reason("deferred_high_load")
                    return AutoDownloadPlan(False, True, eff.mode, self._generation, code, en, zh)
            code, en, zh = _reason("auto_download_allowed")
            return AutoDownloadPlan(True, False, eff.mode, self._generation, code, en, zh)

    # ---- tasks and plans --------------------------------------------------
    def begin_task(self, kind: str, trigger: str = "auto", *, busy: Optional[CaptureBusyState] = None) -> Optional[TaskToken]:
        """ZH: 登记后台任务并返回带 generation 的令牌；自动检查/自动下载先过策略门禁；令牌在策略变更/取消后失效。调用方仍须先通过 startup/manual/auto_download 计划再发起真实网络。
        EN: Register a background task and return a generation-bound token; automatic check/download pass policy gates first; tokens become invalid after policy changes/cancellation. Callers must still obtain a startup/manual/auto-download plan before touching the network."""
        with self._lock:
            self._ensure_bootstrapped()
            if kind not in ("check", "download"):
                raise UpdatePolicyError("unknown task kind", "bad_task_kind")
            if trigger not in ("auto", "manual"):
                raise UpdatePolicyError("unknown task trigger", "bad_task_trigger")
            eff = self._effective_locked()
            if trigger == "auto":
                if self._suppress_auto or self.runtime.offline:
                    return None
                if kind == "check":
                    if eff.mode not in AUTO_CHECK_MODES or not eff.allow_network:
                        return None
                else:
                    plan = self.auto_download_plan(busy)
                    if not plan.allowed:
                        return None
            token = TaskToken(token_id=secrets.token_hex(8), kind=kind, trigger=trigger,
                              generation=self._generation, issued_utc=self._now_utc())
            self._state.tasks[token.token_id] = token
            return token

    def task_current(self, token: Optional[TaskToken]) -> bool:
        with self._lock:
            if token is None:
                return False
            cur = self._state.tasks.get(token.token_id)
            return bool(cur is not None and cur.generation == self._generation and token.generation == self._generation)

    def finish_task(self, token: Optional[TaskToken], *, ok: bool = True) -> bool:
        """ZH: 仅接受仍有效的令牌；返回结果是否被允许提交（旧令牌返回 False）。 EN: Accept only current tokens; returns whether the result may be committed (False for stale tokens)."""
        with self._lock:
            if not self.task_current(token):
                return False
            self._state.tasks.pop(token.token_id, None)
            return True

    def _cancel_tasks(self, reason: str) -> int:
        count = len(self._state.tasks)
        self._state.tasks.clear()
        if count:
            self._state.invalidations += 1
            self._state.last_invalidation_reason = reason
        return count

    def issue_plan(self, identity: Optional[Mapping[str, Any]] = None, *, purpose: str = "install_prompt",
                   version: str = "", mode: Optional[str] = None, source: str = "", channel: str = "",
                   sha256: str = "") -> Optional[PlanTicket]:
        """ZH: 为已验证的安装包登记待安装计划；计划绑定 generation/身份哈希。任何策略/来源/通道/跳过/缓存/稍后变化都应撤销；退出自动还需当前 update_on_exit 能力。
        EN: Register a pending install plan for a verified package; bound to the generation/identity hash. Any policy/source/channel/skip/cache/Later change must revoke it; update-on-exit additionally requires the current update_on_exit capability."""
        with self._lock:
            self._ensure_bootstrapped()
            eff = self._effective_locked()
            ident = dict(identity or {})
            if version:
                ident["version"] = str(version)
            if source:
                ident["source"] = str(source)
            if channel:
                ident["channel"] = str(channel)
            if sha256:
                ident["sha256"] = str(sha256)
            if not ident:
                raise UpdatePolicyError("plan identity is required", "plan_identity_required")
            try:
                canon = json.dumps(ident, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            except Exception as exc:
                raise UpdatePolicyError("plan identity is not serialisable", "bad_plan_identity") from exc
            ident_hash = hashlib.sha256(canon.encode("utf-8")).hexdigest()
            if purpose not in ("install_prompt", "exit_auto"):
                raise UpdatePolicyError("unknown plan purpose", "bad_plan_purpose")
            exit_ok = bool(eff.exit_auto_install and eff.allow_network and not self.runtime.offline and not self._suppress_auto)
            if purpose == "exit_auto" and not exit_ok:
                return None
            ticket = PlanTicket(token_id=secrets.token_hex(8), generation=self._generation, identity_hash=ident_hash,
                                version=str(ident.get("version", version) or ""), mode=eff.mode, purpose=purpose,
                                exit_auto_eligible=exit_ok, created_utc=self._now_utc())
            self._state.plan = ticket
            self._state.plan_identity = ident
            self._state.exit_auto_claimed = False
            self._state.exit_auto_started = False
            return ticket

    def current_plan(self) -> Optional[dict]:
        """ZH: 返回当前待安装计划与其身份副本（只读快照）。 EN: Read-only snapshot of the current pending plan and its identity."""
        with self._lock:
            if self._state.plan is None:
                return None
            return {"ticket": self._state.plan, "identity": dict(self._state.plan_identity or {}),
                    "current": self.is_plan_current(self._state.plan)}

    def is_plan_current(self, ticket: Optional[PlanTicket]) -> bool:
        with self._lock:
            if ticket is None or self._state.plan is None:
                return False
            if ticket.token_id != self._state.plan.token_id or ticket.generation != self._generation:
                return False
            if self._state.plan.generation != self._generation:
                return False
            eff = self._effective_locked()
            if ticket.purpose == "exit_auto" and not eff.exit_auto_install:
                return False
            return True

    def invalidate_plan(self, reason: str = "invalidated") -> bool:
        """ZH: 撤销当前待安装计划（不改变偏好、不递增 generation；旧 ticket 因 token 不匹配自然失效）。 EN: Revoke the current pending install plan (preferences and generation stay; old tickets fail because their token no longer matches)."""
        with self._lock:
            had = self._state.plan is not None
            self._state.plan = None
            self._state.plan_identity = None
            self._state.exit_auto_claimed = False
            self._state.exit_auto_started = False
            if had:
                self._state.invalidations += 1
            self._state.last_invalidation_reason = str(reason or "invalidated")
            return had

    def _invalidate_everything(self, reason: str) -> tuple[int, bool]:
        self._generation += 1
        self._state.generation = self._generation
        n = self._cancel_tasks(reason)
        had = self.invalidate_plan(reason)
        return n, had

    def note_user_deferred(self, version: str = "") -> bool:
        """ZH: 用户选择“稍后”/Esc/取消一次性安装确认：撤销计划，禁止本次退出自动执行；用户可再主动安排。 EN: User chose Later/Esc/cancelled the one-shot install confirmation: revoke the plan so this exit cannot auto-install; the user may arrange it again explicitly."""
        with self._lock:
            return self.invalidate_plan("user_deferred")

    def defer_plan(self, version: str = "") -> bool:
        with self._lock:
            return self.invalidate_plan("user_deferred")

    def note_source_changed(self) -> dict:
        with self._lock:
            return self._environment_changed("source_changed")

    def note_channel_changed(self) -> dict:
        with self._lock:
            return self._environment_changed("channel_changed")

    def note_environment_changed(self, reason: str = "environment_changed") -> dict:
        with self._lock:
            return self._environment_changed(str(reason or "environment_changed"))

    def _environment_changed(self, reason: str) -> dict:
        self._ensure_bootstrapped()
        downgraded_from = ""
        persist_error = ""
        changed = False
        cap = self._exit_auto_capability_locked()
        if self.snapshot.mode == MODE_UPDATE_ON_EXIT and not cap.available:
            target = replace(self.snapshot, mode=MODE_DOWNLOAD_ASK, allow_network=True,
                             updated_utc=self._now_utc(), migrated_from="exit_auto_downgrade",
                             needs_confirmation=False, issue="")
            ok, err = self._persist_snapshot(target)
            self.snapshot = target
            downgraded_from = MODE_UPDATE_ON_EXIT
            changed = True
            if not ok:
                persist_error = err or "write_failed"
                self._suppress("policy_not_persisted")
                self._needs_confirmation = True
        tasks, plan = self._invalidate_everything(reason)
        eff = self._effective_locked()
        return {"reason_code": reason, "changed": changed, "downgraded_from": downgraded_from,
                "persist_error": persist_error, "revoked_tasks": tasks, "revoked_plan": plan,
                "generation": self._generation, "mode": eff.mode, "allow_network": eff.allow_network,
                "effective": eff}

    def note_version_skipped(self, version: str = "") -> dict:
        """ZH: 跳过该版本：撤销旧计划与下载/检查任务，generation 递增。 EN: Skip this version: revoke old plans and download/check tasks and bump the generation."""
        with self._lock:
            self._ensure_bootstrapped()
            tasks, plan = self._invalidate_everything("version_skipped")
            return {"reason_code": "version_skipped", "version": str(version or ""), "revoked_tasks": tasks,
                    "revoked_plan": plan, "generation": self._generation}

    def note_cache_cleared(self) -> dict:
        with self._lock:
            self._ensure_bootstrapped()
            tasks, plan = self._invalidate_everything("cache_cleared")
            return {"reason_code": "cache_cleared", "revoked_tasks": tasks, "revoked_plan": plan,
                    "generation": self._generation}

    def note_setting_changed(self, reason: str = "setting_changed") -> dict:
        with self._lock:
            self._ensure_bootstrapped()
            tasks, plan = self._invalidate_everything(str(reason or "setting_changed"))
            return {"reason_code": str(reason or "setting_changed"), "revoked_tasks": tasks,
                    "revoked_plan": plan, "generation": self._generation}

    def cancel_download(self, reason: str = "user_cancelled") -> dict:
        with self._lock:
            self._ensure_bootstrapped()
            tasks, plan = self._invalidate_everything(str(reason or "user_cancelled"))
            return {"reason_code": str(reason or "user_cancelled"), "revoked_tasks": tasks,
                    "revoked_plan": plan, "generation": self._generation}

    # ---- change preferences -----------------------------------------------
    def _requested_target(self, mode: str, requested_network: Optional[bool], *, keep_network_for_manual: bool) -> tuple[str, bool, str]:
        cap = self._exit_auto_capability_locked()
        if mode not in MODES:
            raise UpdatePolicyError("invalid update mode", "invalid_mode")
        if mode == MODE_MANUAL:
            allow = self.snapshot.allow_network if keep_network_for_manual else bool(requested_network)
        else:
            allow = True
        target_mode = mode
        downgraded = ""
        if target_mode == MODE_UPDATE_ON_EXIT and not cap.available:
            target_mode = MODE_DOWNLOAD_ASK
            allow = True
            downgraded = MODE_UPDATE_ON_EXIT
        return target_mode, bool(allow), downgraded

    def _apply_target(self, target_mode: str, allow: bool, *, requested_mode: str, downgraded_from: str,
                      reason: str) -> PolicyChangeResult:
        cap = self._exit_auto_capability_locked()
        if target_mode == MODE_UPDATE_ON_EXIT and not cap.available:
            target_mode = MODE_DOWNLOAD_ASK
            allow = True
            downgraded_from = MODE_UPDATE_ON_EXIT
        target = PolicySnapshot(mode=target_mode, allow_network=bool(allow), schema=POLICY_SCHEMA,
                                updated_utc=self._now_utc(), migrated_from="user")
        cur = self.snapshot
        if target.mode == cur.mode and target.allow_network == cur.allow_network and not self._needs_confirmation and not cur.needs_confirmation:
            eff = self._effective_locked()
            code = "exit_auto_unavailable" if downgraded_from else "unchanged"
            en = "Update-on-exit is unavailable; stored as download-and-ask." if downgraded_from else "Policy unchanged."
            zh = "退出自动更新不可用；已按自动下载、安装前询问存储。" if downgraded_from else "策略未变化。"
            return PolicyChangeResult(ok=True, applied=False, changed=False, requested_mode=requested_mode,
                                      mode=eff.mode, allow_network=eff.allow_network, downgraded_from=downgraded_from,
                                      persist_error="", reason_code=code, reason_en=en, reason_zh=zh,
                                      revoked_tasks=0, revoked_plan=False, generation=self._generation,
                                      needs_confirmation=eff.needs_confirmation, effective=eff, snapshot=cur)
        old_rank = MODE_RANK.get(cur.mode, 0)
        new_rank = MODE_RANK.get(target.mode, 0)
        expansion = (new_rank > old_rank) or (target.allow_network and not cur.allow_network) or (new_rank == old_rank and target.allow_network and not cur.allow_network)
        ok, err = self._persist_snapshot(target)
        if ok:
            self._suppress_auto = False
            self._suppress_reason = ""
            self._needs_confirmation = False
            self.snapshot = target
            tasks, plan = self._invalidate_everything(reason)
            eff = self._effective_locked()
            if downgraded_from:
                code = "exit_auto_unavailable"
                en = "Update-on-exit is unavailable on this build; stored as download-and-ask."
                zh = "当前构建不支持退出自动安装；已按自动下载、安装前询问存储。"
            else:
                code = "policy_applied"
                en = "Update preferences saved and effective."
                zh = "更新偏好已保存并生效。"
            return PolicyChangeResult(ok=True, applied=True, changed=True, requested_mode=requested_mode,
                                      mode=eff.mode, allow_network=eff.allow_network, downgraded_from=downgraded_from,
                                      persist_error="", reason_code=code, reason_en=en, reason_zh=zh,
                                      revoked_tasks=tasks, revoked_plan=plan, generation=self._generation,
                                      needs_confirmation=eff.needs_confirmation, effective=eff, snapshot=target)
        # ZH: 写入失败：不得扩大授权；若目标更严格或相同，可在本会话内按更安全目标运行，但不假装已持久化。
        # EN: Persist failure: never expand authorisation; if the target is stricter or equal, run the safer in-session target without pretending it was persisted.
        self._suppress("policy_not_persisted")
        self._needs_confirmation = True
        tasks, plan = self._invalidate_everything(reason + "_not_persisted")
        if not expansion:
            t2 = replace(target, needs_confirmation=True, updated_utc=cur.updated_utc, migrated_from="session_only_not_persisted")
            self.snapshot = t2
            applied = True
            mode = t2.mode
            allow_n = t2.allow_network
            changed = True
            code = "policy_not_persisted_applied_safer_in_session"
            en = "Could not save preferences; the safer target is applied for this session only. Confirm in Preferences."
            zh = "更新偏好未能写入；本次会话按更安全的设置运行。请在首选项确认。"
        else:
            applied = False
            changed = False
            mode = self.snapshot.mode
            allow_n = self.snapshot.allow_network
            code = "policy_not_persisted"
            en = "Could not save preferences; the requested change was not applied. Confirm in Preferences."
            zh = "更新偏好未能写入；请求的更改未生效。请在首选项确认。"
        eff = self._effective_locked()
        return PolicyChangeResult(ok=False, applied=applied, changed=changed, requested_mode=requested_mode,
                                  mode=mode, allow_network=allow_n, downgraded_from=downgraded_from,
                                  persist_error=err or "write_failed", reason_code=code, reason_en=en, reason_zh=zh,
                                  revoked_tasks=tasks, revoked_plan=plan, generation=self._generation,
                                  needs_confirmation=True, effective=eff, snapshot=self.snapshot)

    def set_mode(self, mode: str, *, explicit: bool = True) -> PolicyChangeResult:
        """ZH: 更改档位。自动档隐含联网；manual 保留当前联网开关（可从高档降为仅手动联网）。降档/任何变化都会撤销计划与任务并递增 generation。
        EN: Change the mode. Automatic modes imply network; manual keeps the current network switch (so a higher mode can be lowered to manual-only online). Any change revokes plans/tasks and bumps the generation."""
        with self._lock:
            self._ensure_bootstrapped()
            requested = str(mode or "").strip()
            target_mode, allow, downgraded = self._requested_target(requested, None, keep_network_for_manual=True)
            return self._apply_target(target_mode, allow, requested_mode=requested, downgraded_from=downgraded, reason="user_mode_change")

    def set_network(self, enabled: bool) -> PolicyChangeResult:
        """ZH: 总开关。关闭：降为 manual 且未授权并撤销计划/任务；再次打开只回到 manual 联网，不恢复自动档。开启时保留当前档位（manual 仍为 manual）。
        EN: Master switch. Off: demote to manual offline and revoke plans/tasks; turning it back on yields manual online, never restoring an automatic mode. On: keep the current mode (manual stays manual)."""
        with self._lock:
            self._ensure_bootstrapped()
            enabled = bool(enabled)
            cur = self.snapshot
            if not enabled:
                return self._apply_target(MODE_MANUAL, False, requested_mode=MODE_MANUAL, downgraded_from="", reason="network_disabled")
            target_mode = cur.mode
            downgraded = ""
            if target_mode == MODE_UPDATE_ON_EXIT and not self._exit_auto_capability_locked().available:
                target_mode = MODE_DOWNLOAD_ASK
                downgraded = MODE_UPDATE_ON_EXIT
            return self._apply_target(target_mode, True, requested_mode=target_mode, downgraded_from=downgraded, reason="network_enabled")

    def apply_policy(self, mode: str, allow_network: bool) -> PolicyChangeResult:
        """ZH: UI 保存入口：自动档忽略 allow_network=false（选择自动档即授权联网）；manual 使用传入开关；能力不足时 update_on_exit 存为 download_ask。
        EN: UI save entry: automatic modes ignore allow_network=false (choosing them authorises network); manual uses the supplied switch; update_on_exit is stored as download_ask when capability is unavailable."""
        with self._lock:
            self._ensure_bootstrapped()
            requested = str(mode or "").strip()
            target_mode, allow, downgraded = self._requested_target(requested, bool(allow_network), keep_network_for_manual=False)
            return self._apply_target(target_mode, allow, requested_mode=requested, downgraded_from=downgraded, reason="user_policy_change")

    def note_exit_cancelled(self) -> None:
        with self._lock:
            self._state.last_invalidation_reason = "exit_cancelled"

    # ---- exit auto decision -----------------------------------------------
    def exit_auto_decision(self, conditions: Optional[ExitConditions] = None) -> ExitAutoDecision:
        """ZH: 退出自动安装的最终判定。仅正常主动退出、计划仍有效、设置未变、无采集/录制/固件/保存/其他实例且能力可用时放行一次；忙/不明/设置变化撤销本次计划；未看到提示/取消退出保留计划。
        EN: Final update-on-exit decision. Allows one execution only on a normal user exit with a current plan, unchanged settings, no capture/recording/firmware/save/other instance and an available capability; busy/unknown/settings changes revoke this plan, while a prompt not seen or a cancelled exit keeps it."""
        with self._lock:
            self._ensure_bootstrapped()
            cond = conditions or ExitConditions()
            eff = self._effective_locked()
            cap = eff.exit_auto_capability

            def deny(code: str, *, revoke: bool = False, reason_key: Optional[str] = None) -> ExitAutoDecision:
                rcode, en, zh = _reason(reason_key or code)
                revoked = self.invalidate_plan(code) if revoke else False
                return ExitAutoDecision(allowed=False, reason_code=rcode, reason_en=en, reason_zh=zh, mode=eff.mode,
                                        generation=self._generation, revoked_plan=revoked, capability=cap, effective=eff)

            # ZH: 用户明确“本次跳过”优先，直接撤销计划；没机会看到提示则保留计划。
            # EN: An explicit "skip this time" wins and revokes the plan; if the prompt was never seen the plan is kept.
            if cond.skip_this_time:
                return deny("exit_auto_skipped_this_time", revoke=True)
            if cond.prompt_not_seen:
                return deny("exit_prompt_not_seen")
            if cond.exit_cancelled:
                return deny("exit_cancelled")
            if (not cond.user_initiated_normal_exit) or cond.system_shutdown or cond.external_close_request or cond.upgrade_handoff or cond.logoff or cond.hidden_background or cond.test_exit:
                return deny("not_normal_user_exit")
            # ZH: 任何繁忙/状态不明/设置变化/新实例/校验失败 → 撤销本次执行。
            # EN: Any busy state, unknown state, settings change, new instance or failed verification revokes this execution.
            if (cond.acquisition_active or cond.recording or cond.save_pending or cond.unconfirmed_stop
                    or cond.firmware_busy or cond.unsaved_work or int(cond.other_instances or 0) > 0
                    or (not cond.instance_state_known) or cond.setting_changed or cond.plan_validation_failed):
                return deny("exit_busy_or_unknown", revoke=True)
            if self._state.exit_auto_claimed:
                return deny("exit_auto_already_consumed")
            if self._state.exit_auto_started:
                return deny("exit_auto_already_consumed")
            ticket = self._state.plan
            if ticket is None or not self.is_plan_current(ticket):
                return deny("exit_plan_unavailable")
            if eff.mode != MODE_UPDATE_ON_EXIT or not cap.available or not eff.exit_auto_install:
                if not cap.available:
                    return deny("exit_auto_unavailable_plan", revoke=True)
                return deny("exit_auto_unavailable_plan")
            if (not eff.allow_network) or self.runtime.offline or self._suppress_auto:
                return deny("exit_auto_not_authorized", revoke=True)
            if not ticket.exit_auto_eligible:
                return deny("exit_auto_not_authorized", revoke=True)
            identity = dict(self._state.plan_identity or {})
            version = ticket.version
            # ZH: 放行即一次性消费计划；任何第二次调用都拒绝，避免重复执行。
            # EN: Allowing consumes the plan exactly once; any second call is refused to prevent double execution.
            self._state.plan = None
            self._state.plan_identity = None
            self._state.exit_auto_claimed = True
            self._state.invalidations += 1
            self._state.last_invalidation_reason = "exit_auto_claimed"
            rcode, en, zh = _reason("exit_auto_allowed")
            return ExitAutoDecision(allowed=True, reason_code=rcode, reason_en=en, reason_zh=zh, mode=eff.mode,
                                    generation=self._generation, ticket=ticket, identity=identity, version=version,
                                    revoked_plan=False, exit_auto_claimed=True, capability=cap, effective=eff)

    def exit_auto_started(self, decision: Optional[ExitAutoDecision]) -> bool:
        """ZH: 记录退出自动交接已真正交给启动器；仅接受刚刚放行的同一 ticket（防止旧确认覆盖新请求）。 EN: Record that an allowed exit-auto decision was actually handed to the launcher; accepts only the just-allowed ticket (so old confirmations cannot override a new request)."""
        with self._lock:
            if decision is None or not decision.allowed or decision.ticket is None:
                return False
            if not self.is_generation_current(decision.generation):
                return False
            if not self._state.exit_auto_claimed:
                return False
            if self._state.exit_auto_started:
                return False
            if self._state.plan is not None or self._state.plan_identity is not None:
                return False
            self._state.last_invalidation_reason = "exit_auto_started"
            self._state.exit_auto_started = True
            return True

    # ---- introspection for tests / UI -------------------------------------
    def state_snapshot(self) -> dict:
        with self._lock:
            return {"generation": self._generation, "mode": self.snapshot.mode,
                    "allow_network": self.snapshot.allow_network, "tasks": sorted(self._state.tasks.keys()),
                    "plan": (self._state.plan.token_id if self._state.plan else ""),
                    "plan_version": (self._state.plan.version if self._state.plan else ""),
                    "exit_auto_claimed": bool(self._state.exit_auto_claimed),
                    "exit_auto_started": bool(self._state.exit_auto_started),
                    "startup_claimed": bool(self._state.startup_claimed),
                    "invalidations": self._state.invalidations,
                    "last_invalidation_reason": self._state.last_invalidation_reason,
                    "suppress_auto": bool(self._suppress_auto), "suppress_reason": self._suppress_reason,
                    "needs_confirmation": bool(self._needs_confirmation or self.snapshot.needs_confirmation)}

    def bootstrap_result(self) -> Optional[BootstrapResult]:
        with self._lock:
            return self._bootstrap_result

    def handoff_eligibility(self) -> tuple[bool, str]:
        return self._handoff_eligibility()


# ---------------------------------------------------------------------------
# Optional per-user exit-auto lease | ZH: 退出自动单实例租约（可选辅助）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LeaseResult:
    acquired: bool
    reason_code: str
    holder_nonce: str = ""
    document: Optional[dict] = None


class ExitAutoLease:
    """ZH: 基于 O_EXCL 的每用户退出自动租约，避免两个客户端同时执行同一更新；调用方获得租约后仍须通过 exit_auto_decision。过期租约仅在 TTL 后回收，释放只删除自己的 nonce。
    EN: Per-user update-on-exit lease based on O_EXCL so two clients cannot execute the same update at once; callers still need exit_auto_decision after acquiring it. Expired leases are reclaimed only after the TTL and release deletes only the caller nonce."""

    LEASE_NAME = "update_exit_auto_lease.json"
    LEASE_KIND = "arrayreader.exit_auto_lease"

    def __init__(self, data_dir: Any = None, *, ttl: int = 120, now_fn: Optional[Callable[[], float]] = None):
        self.data_dir = Path(data_dir) if data_dir is not None else default_app_data_dir()
        self.ttl = max(1, int(ttl))
        self.now_fn = now_fn or time.time

    def path(self) -> Path:
        return self.data_dir / self.LEASE_NAME

    @staticmethod
    def _nonce() -> str:
        return secrets.token_hex(12)

    def _read(self, path: Optional[Path] = None) -> Optional[dict]:
        try:
            doc = json.loads((path or self.path()).read_text(encoding="utf-8-sig"))
            return doc if isinstance(doc, dict) else None
        except Exception:
            return None

    def _expired(self, doc: dict, now: float) -> bool:
        created = _parse_utc(doc.get("created_utc"))
        if created is None:
            return True
        return (now - created.timestamp()) > self.ttl

    def acquire(self, *, pid: Optional[int] = None, nonce: Optional[str] = None) -> LeaseResult:
        with _LEASE_LOCK:
            own = str(nonce or self._nonce())
            now = float(self.now_fn())
            doc = {"schema": 1, "kind": self.LEASE_KIND, "pid": int(os.getpid() if pid is None else pid),
                   "nonce": own, "created_utc": _utc_text(_epoch_to_utc(now))}
            path = self.path()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return LeaseResult(False, "lease_io_error:" + type(exc).__name__)
            for _ in range(3):
                try:
                    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
                    try:
                        os.write(fd, json.dumps(doc, ensure_ascii=True, separators=(",", ":")).encode("ascii"))
                        try:
                            os.fsync(fd)
                        except OSError:
                            pass
                    finally:
                        os.close(fd)
                    return LeaseResult(True, "lease_acquired", own, doc)
                except FileExistsError:
                    existing = self._read()
                    if existing is None:
                        # ZH: 损坏租约按过期处理，安全回收。 EN: A corrupt lease is treated as expired and safely reclaimed.
                        self._reclaim(None, now)
                        continue
                    if not self._expired(existing, now):
                        return LeaseResult(False, "lease_held", str(existing.get("nonce") or ""), existing)
                    self._reclaim(existing, now)
                except OSError as exc:
                    return LeaseResult(False, "lease_io_error:" + type(exc).__name__)
            return LeaseResult(False, "lease_held")

    def _reclaim(self, expected: Optional[dict], now: float) -> bool:
        path = self.path()
        stale_claim = path.with_name(path.name + ".stale." + secrets.token_hex(6))
        try:
            os.rename(str(path), str(stale_claim))
        except FileNotFoundError:
            return False
        except OSError:
            return False
        moved = self._read(stale_claim)
        own_expected = expected is not None and moved is not None and moved.get("nonce") != expected.get("nonce")
        if moved is not None and (not self._expired(moved, now)) and own_expected:
            # ZH: 误移了另一进程刚创建的新租约，尽量原样放回。 EN: A newly created lease from another process was moved; put it back if possible.
            try:
                if not path.exists():
                    os.replace(str(stale_claim), str(path))
                    return False
            except OSError:
                pass
        try:
            stale_claim.unlink(missing_ok=True)
        except OSError:
            pass
        return True

    def release(self, nonce: Optional[str] = None) -> bool:
        """ZH: 仅释放自己的 nonce；不删除其他客户端持有的租约。 EN: Release only the caller nonce; never delete a lease held by another client."""
        with _LEASE_LOCK:
            path = self.path()
            doc = self._read(path)
            if doc is None:
                return False
            if nonce is not None and str(doc.get("nonce") or "") != str(nonce):
                return False
            try:
                path.unlink(missing_ok=True)
                return True
            except OSError:
                return False

    def status(self) -> Optional[dict]:
        with _LEASE_LOCK:
            doc = self._read()
            if doc is None:
                return None
            cur = dict(doc)
            cur["expired"] = self._expired(doc, float(self.now_fn()))
            return cur


_LEASE_LOCK = threading.RLock()
