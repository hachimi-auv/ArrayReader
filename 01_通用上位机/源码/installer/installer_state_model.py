"""ZH: Inno Setup 生命周期的一次性 Python 镜像，供真实阶段顺序与反馈01回归测试使用（不代替实际安装）。
EN: One-shot Python mirror of the Inno Setup lifecycle for real-order stage and feedback-01 regression tests (not a substitute for installing).

ZH: 关键顺序：目录纯判断（欢迎页不再探测）→ 任务页按 WizardDirValue 重算并同步原生复选框/隐藏任务 → Ready 摘要 → PrepareToInstall 处理旧实例 → ssInstall 冻结最终目录的升级状态 → 复制文件 → ssPostInstall 只读冻结值。
EN: Key order: pure folder probe (welcome no longer probes) -> tasks page re-evaluates from WizardDirValue and syncs native checkboxes/hidden tasks -> Ready summary -> PrepareToInstall handles running instances -> ssInstall freezes upgrade state from the final folder -> copy files -> ssPostInstall uses only the frozen value.
"""
from __future__ import annotations
import json
import os
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

CLOSE_REQUEST_NAME = "update_close_request.json"
CLOSE_ACK_NAME = "update_close_ack.json"
CLOSE_ACK_PID_PREFIX = "update_close_ack."
CLOSE_ACK_PID_EXT = ".json"
CLOSE_KIND_REQUEST = "arrayreader.update.close"
CLOSE_KIND_ACK = "arrayreader.update.close.ack"
CLOSE_ACK_STATUSES = ("waiting", "exiting", "declined")
CLOSE_DECLINE_REASONS = ("recording", "device_busy", "save_failed", "user_cancelled", "capture_active", "firmware_busy", "target_changed", "timeout")
CLOSE_SCHEMA = 1
CLOSE_ACK_GRACE_TICKS = 32
CLOSE_MAX_WAIT_TICKS = 180
CLOSE_LEGACY_TICKS = 80
CLOSE_POLL_MS = 250
MAX_CLOSE_ATTEMPTS = 6
CLOSE_LEGACY_MAX_VERSION = (1, 3, 0, 0)
RM_ERROR_SUCCESS = 0
RM_ERROR_MORE_DATA = 234
RM_ERROR_INVALID_DATA = 13
RM_QUERY_EXCEPTION_CODE = 12200
RM_QUERY_MAX_ATTEMPTS = 8
RM_QUERY_MAX_RECORDS = 4096


def _wrapped_line_count(text, width_units, font_scale=1.0):
    """ZH: 按设计单位估算自动换行行数（CJK 双宽、其它单宽）；仅用于静态边界模型，不替代原生测量。 EN: Estimate wrapped line count in design units (CJK double-width, other single-width); used only by the static bounds model, never a substitute for native measurement."""
    width = max(1.0, float(width_units) / max(0.1, float(font_scale)))
    lines = 0
    for para in str(text or "").replace("\r\n", "\n").split("\n"):
        used = 0.0
        count = 1
        for ch in para:
            unit = 16.0 if ord(ch) > 0x2E7F else 8.0
            if used + unit > width and used > 0:
                count += 1
                used = 0.0
            used += unit
        lines += count
    return max(1, lines)


def normalize_destination(value) -> str:
    """ZH: 规范化目录：去首尾空白、斜杠转反斜杠、去末尾反斜杠（保留盘符根）；保留大小写，比较时忽略大小写。 EN: Normalize a folder: trim, convert slashes, strip trailing backslashes except the drive root; case is preserved and comparisons ignore case."""
    text = str(value or "").strip().replace("/", "\\")
    while len(text) > 3 and text.endswith("\\"):
        text = text[:-1]
    return text


def is_absolute_destination(value) -> bool:
    """ZH: 只接受绝对 Windows 路径（盘符或 UNC），空路径和相对路径一律拒绝，避免误查当前工作目录。 EN: Accept only absolute Windows paths (drive letter or UNC); empty and relative paths are rejected so the current working directory is never queried."""
    text = normalize_destination(value)
    if len(text) >= 3 and text[0].isalpha() and text[1] == ":" and text[2] == "\\":
        return True
    return len(text) >= 2 and text.startswith("\\\\")


def directory_has_installation(value) -> bool:
    """ZH: 给定目录的纯判断：空/相对路径返回 False，只查看该目录下的 ArrayReader.exe；不展开 {app}、不读 WizardForm、不写文件。 EN: Pure check for a given folder: empty/relative paths return False and only ArrayReader.exe under that folder is inspected; {app} is never expanded, WizardForm is never read and nothing is written."""
    text = normalize_destination(value)
    if not text or not is_absolute_destination(text):
        return False
    try:
        return (Path(text) / "ArrayReader.exe").is_file()
    except OSError:
        return False


def close_check_message_key(error_code, error_kind=None) -> str:
    """ZH: 镜像 .iss 的 CloseCheckMessage：异常与数据不一致使用专用提示，其余 API 错误使用 CloseCheckUnavailable。 EN: Mirror CloseCheckMessage in the .iss: exceptions and inconsistent data use dedicated messages; other API errors use CloseCheckUnavailable."""
    if error_kind == "exception" or int(error_code or 0) == RM_QUERY_EXCEPTION_CODE:
        return "CloseCheckException"
    if error_kind == "inconsistent" or int(error_code or 0) == RM_ERROR_INVALID_DATA:
        return "CloseCheckInconsistent"
    return "CloseCheckUnavailable"


def query_target_processes(target_dir, rm, *, file_exists=None):
    """ZH: 镜像 ArrayReader.iss 的 QueryTargetProcesses：只注册目标 ArrayReader.exe；只在 ERROR_MORE_DATA 时按 Needed 扩容并有限次重试，成功时仅按实际填充的 Have 写入 PIDs；空列表/失败/异常由本函数结束会话，非空成功保留会话供 legacy RmShutdown。`rm` 须提供 start_session(flags, key)->(rc, handle)、register_resources(handle, files)->rc、get_list(handle, needed, have)->(rc, needed_out, have_out, records)、end_session(handle)->rc。 EN: Mirror QueryTargetProcesses in ArrayReader.iss: register only the target ArrayReader.exe; grow on ERROR_MORE_DATA using Needed and retry a bounded number of times; on success use only the actual filled Have for PIDs; empty success/failure/exception end the session here, while non-empty success leaves it open for legacy RmShutdown. `rm` must provide start_session(flags, key)->(rc, handle), register_resources(handle, files)->rc, get_list(handle, needed, have)->(rc, needed_out, have_out, records), end_session(handle)->rc."""
    result = {"ok": False, "pids": [], "error_code": 0, "error_kind": "api", "exception": None, "attempts": 0,
              "session_handle": 0, "session_open": False, "ended_sessions": [], "requests": []}
    normalized = normalize_destination(target_dir)
    if not is_absolute_destination(normalized):
        result.update({"ok": True, "error_kind": "none"})
        return result
    exe_path = Path(normalized) / "ArrayReader.exe"
    exists = exe_path.is_file() if file_exists is None else bool(file_exists(normalized))
    if not exists:
        result.update({"ok": True, "error_kind": "none"})
        return result
    handle = 0
    ended = result["ended_sessions"]

    def end_session():
        """ZH: 结束本次 RM 会话并记录，供所有权断言。 EN: End this RM session and record it for ownership assertions."""
        nonlocal handle
        if handle != 0:
            try:
                rm.end_session(handle)
            finally:
                ended.append(handle)
                handle = 0
                result["session_open"] = False

    try:
        start_out = rm.start_session(0, "model-session-key")
        if isinstance(start_out, tuple):
            start_rc, start_handle = int(start_out[0]), int(start_out[1])
        else:
            start_rc, start_handle = RM_ERROR_SUCCESS, int(start_out)
        handle = start_handle
        result["session_handle"] = handle
        result["session_open"] = start_rc == RM_ERROR_SUCCESS and handle != 0
        if start_rc != RM_ERROR_SUCCESS:
            result.update({"error_code": start_rc, "error_kind": "api", "session_handle": 0, "session_open": False})
            return result
        rc = int(rm.register_resources(handle, [str(exe_path)]))
        if rc != RM_ERROR_SUCCESS:
            result.update({"error_code": rc, "error_kind": "api"})
            end_session()
            return result
        allocated = 1
        rc = RM_ERROR_MORE_DATA
        while rc == RM_ERROR_MORE_DATA:
            if result["attempts"] >= RM_QUERY_MAX_ATTEMPTS:
                result.update({"error_code": RM_ERROR_MORE_DATA, "error_kind": "retry_limit"})
                end_session()
                return result
            result["attempts"] += 1
            rc, needed_out, have_out, records = rm.get_list(handle, 0, allocated)
            rc = int(rc); needed_out = int(needed_out or 0); have_out = int(have_out if have_out is not None else 0)
            records = list(records or [])
            result["requests"].append({"needed": needed_out, "have": have_out, "allocated": allocated, "rc": rc})
            if rc == RM_ERROR_MORE_DATA:
                if needed_out <= 0 or needed_out > RM_QUERY_MAX_RECORDS:
                    result.update({"error_code": RM_ERROR_INVALID_DATA, "error_kind": "inconsistent"})
                    end_session()
                    return result
                if needed_out > allocated:
                    allocated = needed_out
                continue
            if rc != RM_ERROR_SUCCESS:
                result.update({"error_code": rc, "error_kind": "api"})
                end_session()
                return result
            if have_out < 0 or have_out > allocated or len(records) < have_out:
                result.update({"error_code": RM_ERROR_INVALID_DATA, "error_kind": "inconsistent"})
                end_session()
                return result
            result["pids"] = [int(x) for x in records[:have_out]]
            result.update({"ok": True, "error_kind": "none"})
            if have_out == 0:
                end_session()
            result["session_handle"] = handle
            return result
        return result
    except Exception as exc:
        result.update({"ok": False, "error_code": RM_QUERY_EXCEPTION_CODE, "error_kind": "exception", "exception": type(exc).__name__ + ": " + str(exc)})
        while True:
            before = handle
            try:
                end_session()
            except Exception:
                handle = 0
            if before == 0 or handle == 0:
                break
        result["pids"] = []
        return result


def utc_now_iso() -> str:
    """ZH: 当前 UTC 时间 ISO 字符串（秒精度、Z 结尾），用于协议时间戳。 EN: Current UTC ISO timestamp at second precision ending in Z for protocol timestamps."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_close_request(target_app_dir, pids, nonce, requested_utc=None) -> dict:
    """ZH: 构建 update_close_request.json 文档；target_app_dir 规范化，pid 为首个目标进程，pids 保留全部目标 PID。 EN: Build the update_close_request.json document; target_app_dir is normalized, pid is the first target process and pids keeps every target PID."""
    clean = [int(pid) for pid in (pids or [])]
    return {
        "schema": CLOSE_SCHEMA,
        "kind": CLOSE_KIND_REQUEST,
        "target_app_dir": normalize_destination(target_app_dir),
        "pid": clean[0] if clean else 0,
        "pids": clean,
        "nonce": str(nonce),
        "requested_utc": requested_utc or utc_now_iso(),
    }


def ack_pid_path(data_dir, pid) -> Path:
    """ZH: 某目标 PID 的 per-PID ack 文件路径 update_close_ack.<pid>.json。 EN: Per-PID ack path update_close_ack.<pid>.json for one target PID."""
    return Path(data_dir) / (CLOSE_ACK_PID_PREFIX + str(int(pid)) + CLOSE_ACK_PID_EXT)


def is_utc_z_timestamp(value) -> bool:
    """ZH: 是否严格为 YYYY-MM-DDTHH:MM:SSZ（固定长度 UTC 秒精度，可按字符串比较）。 EN: Whether the text is exactly YYYY-MM-DDTHH:MM:SSZ (fixed-length UTC seconds, comparable as strings)."""
    text = str(value or "")
    if len(text) != 20 or text[4] != "-" or text[7] != "-" or text[10] != "T" or text[13] != ":" or text[16] != ":" or text[19] != "Z":
        return False
    return all(ch.isdigit() for idx, ch in enumerate(text) if idx not in (4, 7, 10, 13, 16, 19))


def parse_version_tuple(version):
    """ZH: 解析点分数字版本（1-4 段，右侧补 0）；None/非数字/越界返回 None。 EN: Parse a dot-separated numeric version (1-4 parts, right-padded with zeros); return None for None/non-numeric/out-of-range input."""
    if version is None or isinstance(version, bool):
        return None
    text = str(version).strip()
    if not text:
        return None
    parts = text.split(".")
    if not (1 <= len(parts) <= 4):
        return None
    nums = []
    for part in parts:
        if not part.isdigit():
            return None
        value = int(part)
        if value < 0 or value > 65535:
            return None
        nums.append(value)
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums)


def legacy_version_state(version) -> str:
    """ZH: 版本门控：可解析、主版本>0 且 <=1.3.0 才是 confirmed_legacy；缺失/0/不可解析为 unknown，其余为 newer。 EN: Version gate: only parseable, major>0 and <=1.3.0 is confirmed_legacy; missing/zero/unparseable is unknown and the rest is newer."""
    nums = parse_version_tuple(version)
    if nums is None or nums[0] == 0:
        return "unknown"
    return "confirmed_legacy" if nums <= CLOSE_LEGACY_MAX_VERSION else "newer"


def build_close_ack(target_app_dir, pid, nonce, status, reason="", acked_utc=None) -> dict:
    """ZH: 构建 update_close_ack 文档（per-PID/共享镜像同构）；declined 必带允许的 reason，waiting/exiting 的 reason 必须为空。 EN: Build an update_close_ack document (same shape for per-PID/shared mirror); declined requires an allowed reason and waiting/exiting require an empty reason."""
    if status not in CLOSE_ACK_STATUSES:
        raise ValueError("unsupported close-ack status: " + str(status))
    reason = str(reason or "")
    if status == "declined":
        if reason not in CLOSE_DECLINE_REASONS:
            raise ValueError("unsupported close-ack decline reason: " + reason)
    elif reason != "":
        raise ValueError("waiting/exiting close ack must not carry a reason")
    return {
        "schema": CLOSE_SCHEMA,
        "kind": CLOSE_KIND_ACK,
        "target_app_dir": normalize_destination(target_app_dir),
        "pid": int(pid),
        "nonce": str(nonce),
        "status": status,
        "reason": reason,
        "acked_utc": acked_utc or utc_now_iso(),
    }


def parse_close_ack(text):
    """ZH: 解析 ack JSON；非法/非对象返回 None。 EN: Parse ack JSON; returns None for invalid or non-object content."""
    try:
        doc = json.loads(str(text or "").lstrip("\ufeff"))
    except (TypeError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def ack_matches(doc, nonce, target_app_dir, requested_utc=None, target_pids=None) -> bool:
    """ZH: 严格校验 ack：schema/kind/nonce/规范化目录/PID/status/reason/acked_utc（UTC Z 且不早于 requested_utc）；错 nonce/目录/PID/时间或非法 reason 均拒绝。 EN: Strictly validate an ack: schema/kind/nonce/normalized folder/PID/status/reason/acked_utc (UTC Z and not earlier than requested_utc); wrong nonce/folder/PID/time or invalid reason is rejected."""
    if not isinstance(doc, dict):
        return False
    if doc.get("schema") != CLOSE_SCHEMA or doc.get("kind") != CLOSE_KIND_ACK:
        return False
    if str(doc.get("nonce", "")) != str(nonce):
        return False
    if normalize_destination(doc.get("target_app_dir", "")).casefold() != normalize_destination(target_app_dir).casefold():
        return False
    pid = doc.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if target_pids is not None and pid not in {int(p) for p in target_pids}:
        return False
    status = doc.get("status")
    if status not in CLOSE_ACK_STATUSES:
        return False
    reason = doc.get("reason", "")
    if not isinstance(reason, str):
        return False
    if status == "declined":
        if reason not in CLOSE_DECLINE_REASONS:
            return False
    elif reason != "":
        return False
    acked = doc.get("acked_utc")
    if not is_utc_z_timestamp(acked):
        return False
    if requested_utc is not None and str(acked) < str(requested_utc):
        return False
    return True


@dataclass
class RunningInstance:
    """ZH: 测试用运行实例替身：new=新协议（轮询 request，先写 waiting 再写最终 exiting/declined）；legacy=无协议旧版（只接受 Restart Manager 正常关闭）；version 决定 8s 后能否确认旧版，waiting/延迟/多 PID/共享覆盖均由字段模拟。 EN: Test double for a running instance: new=new protocol (polls request, writes waiting then final exiting/declined); legacy=no-protocol old version (only accepts a normal Restart Manager close); version decides legacy confirmation after 8s, while waiting/delay/multi-PID/shared-overwrite are simulated by fields."""

    pid: int
    app_dir: Path
    version: str | None = "1.2.2"
    protocol: str = "legacy"
    response: str = "ignore"
    reason: str = ""
    waiting: bool = True
    waiting_tick: int = 1
    final_delay_ticks: int = 2
    exit_delay_ticks: int = 1
    closes_on_legacy: bool = True
    stuck_after_ack: bool = False
    write_per_pid: bool = True
    mirror_shared: bool = True
    shared_pid_override: int | None = None
    exit_on_retry: bool = False
    running: bool = True
    _waiting_sent: bool = False
    _final_sent: bool = False
    _exit_tick: int | None = None


class InstallerFlow:
    """ZH: 与 installer/ArrayReader.iss 的 [Code] 同语义的最小状态机。 EN: Minimal state machine mirroring the [Code] section of installer/ArrayReader.iss."""

    PAGE_DIRECTIVES = {"DisableWelcomePage": "no", "DisableDirPage": "no"}
    CLOSE_POLICY = {"CloseApplications": "no", "RestartApplications": "no"}
    PAGE_WIDTH = 417
    PAGE_HEIGHT = 237
    SAFE_MARGIN_X = 4
    LABEL_LINE_HEIGHT = 14
    GROUP_HEIGHT = 14
    GAP_NOTE_GROUP = 10
    GAP_GROUP_CHECK = 4
    GAP_BETWEEN_CHECKS = 10
    CHECKBOX_HEIGHT = 17
    BOTTOM_MARGIN = 8
    COMPACT_GAP_NOTE_GROUP = 4
    COMPACT_GAP_CHECKS = 6
    FINISHED_PARENT_HEIGHT = 314
    FINISHED_LABEL_TOP = 76
    FINISHED_LABEL_WIDTH = 301
    FINISHED_RUNLIST_BASE_TOP = 156
    FINISHED_RUNLIST_BASE_HEIGHT = 149
    FINISHED_MIN_RUNLIST_HEIGHT = 40

    def __init__(self, app_dir, data_dir, active_language="chinesesimplified",
                 change_language_task=False, system_language="zh-CN", *,
                 desktop_shortcut=False, silent=False, instances=None, process_query=None):
        """ZH: 位置参数保持双语02既有顺序；新增实例替身/占用查询替身通过关键字参数传入。 EN: Keep the bilingual02 positional parameter order; running-instance and process-query doubles are passed as keyword arguments."""
        self.app_dir = Path(app_dir)
        self.data_dir = Path(data_dir)
        self.active_language = active_language
        self.change_language_task = bool(change_language_task)
        self.system_language = system_language
        self.desktop_shortcut = bool(desktop_shortcut)
        self.silent = bool(silent)
        self.instances = list(instances or [])
        self.process_query = process_query
        self.last_process_query = None
        self.frozen_upgrade = None
        self.upgrade_state_frozen = False
        self.wizard_initialized = False
        self.current_upgrade = False
        self.last_tasks_destination = ""
        self.desktop_checkbox_checked = bool(desktop_shortcut)
        self.language_checkbox_visible = False
        self.language_checkbox_enabled = False
        self.language_checkbox_checked = bool(change_language_task)
        self.tasks_list_visible = True
        self.probe_events = []
        self.events = []
        self.close_events = []
        self.close_trace = {}
        self.prepare_result = None
        self.blocked = False
        self.consent_asked = False
        self.copied = False
        self.cancelled = False
        self.completed = False
        self.warnings = []
        self.writes = []

    def _event(self, name: str, **fields) -> None:
        """ZH: 记录最小化事件名（不含个人路径），对应原生日志字段。 EN: Record a minimal event name without personal paths, mirroring the native log fields."""
        self.events.append((name, dict(fields)))

    def _log_close(self, text: str) -> None:
        """ZH: 记录旧实例处理事件（安装器 /LOG 同样不写个人路径）。 EN: Record a running-instance event (the installer /LOG likewise omits personal paths)."""
        self.close_events.append(text)

    def _probe(self, event: str, dest=None) -> bool:
        """ZH: 仅在向导可用后的页面/冻结路径调用纯目录判断，并记录探测事件。 EN: Call the pure folder probe only from wizard-ready page/freeze paths and record the probe event."""
        target = self.app_dir if dest is None else dest
        result = directory_has_installation(target)
        self.probe_events.append((event, normalize_destination(target)))
        return result

    def _matching_instances(self, *, running_only=True):
        """ZH: 按规范化目标目录（忽略大小写）筛选同目录实例，其他安装目录/便携版不参与。 EN: Filter same-folder instances by normalized target folder (case-insensitive); other install folders and portable copies are never targeted."""
        target = normalize_destination(self.app_dir).casefold()
        out = []
        for inst in self.instances:
            if running_only and not getattr(inst, "running", True):
                continue
            if normalize_destination(inst.app_dir).casefold() == target:
                out.append(inst)
        return out

    def target_dir(self) -> str:
        """ZH: 当前目标目录的规范化字符串（绝对值或测试隔离路径）。 EN: Normalized string of the current target folder (absolute or isolated test path)."""
        return normalize_destination(self.app_dir)

    def is_upgrade_task_page(self) -> bool:
        """ZH: 页面级旧兼容纯探测：看复制前的 EXE；真实脚本只在 InitializeWizard 之后调用。 EN: Legacy page-level pure probe reading the pre-copy EXE; the real script only calls it after InitializeWizard."""
        return directory_has_installation(self.app_dir)

    def language_task_visible(self) -> bool:
        """ZH: “同时更改软件语言”只对当前目标目录已有安装时可见。 EN: The change-language option is visible only when the current destination already has an installation."""
        return directory_has_installation(self.app_dir)

    def initialize_wizard(self) -> None:
        """ZH: 镜像 InitializeWizard：创建控件、隐藏原生任务列表；不调用任何目录探测或 WizardDirValue。 EN: Mirror InitializeWizard: create controls and hide the native task list; performs no folder probe or WizardDirValue call."""
        self.wizard_initialized = True
        self.tasks_list_visible = False
        self._event("initialize_wizard")

    def wizard_dir_value(self) -> str:
        """ZH: 仅 InitializeWizard 后允许读取，镜像 WizardDirValue；提前调用直接报错以守住无早期探测约束。 EN: Readable only after InitializeWizard, mirroring WizardDirValue; an early call raises to enforce the no-early-probe rule."""
        if not self.wizard_initialized:
            raise RuntimeError("WizardDirValue called before InitializeWizard")
        return normalize_destination(self.app_dir)

    def visible_pages(self, silent=None, *, include_update_page=False):
        """ZH: 向导页顺序：语言选择 + 始终显示的欢迎页 + 目录/任务/准备/安装/完成；静默无交互页。不探测目录。 EN: Wizard page order: language dialog + always-shown welcome + directory/tasks/ready/installing/finished; silent has no interactive pages. Never probes the folder."""
        if self.silent if silent is None else silent:
            return []
        pages = ["language", "welcome", "select_dir", "select_tasks"]
        if include_update_page:
            pages.append("update_policy")
        pages.extend(["ready", "installing", "finished"])
        return pages

    def welcome_page_enabled(self) -> bool:
        """ZH: 欢迎页始终启用（无反 Skip 探测）；文案对新装/升级均成立。 EN: Welcome is always enabled (no skip probe); its copy is valid for fresh installs and updates."""
        return True

    def should_skip_page(self, page: str) -> bool:
        """ZH: 镜像无 ShouldSkipPage：任何页都不跳过，也不读取目录。 EN: Mirror the removed ShouldSkipPage: no page is skipped and the folder is never read."""
        return False

    def directory_page_enabled(self) -> bool:
        """ZH: 安装位置页始终存在（DisableDirPage=no），升级也可返回改路径。 EN: The install-location page is always present (DisableDirPage=no), so upgrades can return and change it."""
        return True

    def select_destination(self, new_app_dir) -> None:
        """ZH: 模拟返回安装位置改选目录；不探测、不冻结、不写文件，也不立即改任务勾选。 EN: Simulate returning to Select Directory and choosing another folder; no probe, freeze or write occurs and task checks are not changed until the tasks page reopens."""
        self.app_dir = Path(new_app_dir)

    def enter_tasks_page(self) -> bool:
        """ZH: 模拟 CurPageChanged(wpSelectTasks)：按 WizardDirValue 重算升级身份，同步原生复选框与隐藏任务；改目录或非升级目录清掉改语言勾选。 EN: Mirror CurPageChanged(wpSelectTasks): re-evaluate upgrade identity from WizardDirValue, sync native checkboxes with hidden tasks, and clear the change-language check after a folder change or on a non-upgrade folder."""
        if not self.wizard_initialized:
            raise RuntimeError("tasks page entered before InitializeWizard")
        dest = self.wizard_dir_value()
        upgrade = self._probe("tasks_page", self.app_dir)
        dest_changed = bool(self.last_tasks_destination) and normalize_destination(self.last_tasks_destination).casefold() != dest.casefold()
        if dest_changed or not upgrade:
            self.change_language_task = False
        self.last_tasks_destination = dest
        self.current_upgrade = bool(upgrade)
        self.desktop_checkbox_checked = bool(self.desktop_shortcut)
        self.language_checkbox_visible = bool(upgrade)
        self.language_checkbox_enabled = bool(upgrade)
        self.language_checkbox_checked = bool(upgrade and self.change_language_task)
        self._event("tasks_page", dir_ready=is_absolute_destination(dest), upgrade=bool(upgrade),
                    desktop=self.desktop_checkbox_checked, language=self.language_checkbox_checked)
        return self.change_language_task

    def set_desktop_checkbox(self, checked: bool) -> None:
        """ZH: 模拟点击桌面快捷方式复选框：写入隐藏任务，摘要/[Icons]/完成页读取同一状态。 EN: Simulate toggling the desktop-shortcut checkbox: updates the hidden task that the summary/[Icons]/finished page read."""
        self.desktop_shortcut = bool(checked)
        self.desktop_checkbox_checked = bool(checked)
        self._event("task_desktop", checked=bool(checked))

    def set_language_checkbox(self, checked: bool) -> None:
        """ZH: 模拟点击改语言复选框：仅升级目录可勾选，其它目录强制取消并清任务。 EN: Simulate toggling the change-language checkbox: only upgrade folders can check it; other folders uncheck and clear the task."""
        if not self.current_upgrade:
            self.change_language_task = False
            self.language_checkbox_checked = False
            self._event("task_language", checked=False, blocked=True)
            return
        self.change_language_task = bool(checked)
        self.language_checkbox_checked = bool(checked)
        self._event("task_language", checked=bool(checked))

    def checkbox_state(self) -> dict:
        """ZH: 返回原生复选框与隐藏任务的双向状态供一致性断言。 EN: Return native-checkbox and hidden-task state for two-way consistency assertions."""
        return {
            "tasks_list_visible": self.tasks_list_visible,
            "desktop_checkbox_checked": self.desktop_checkbox_checked,
            "language_checkbox_visible": self.language_checkbox_visible,
            "language_checkbox_enabled": self.language_checkbox_enabled,
            "language_checkbox_checked": self.language_checkbox_checked,
            "task_desktopicon": bool(self.desktop_shortcut),
            "task_changelanguage": bool(self.change_language_task),
            "language_task_visible": self.language_task_visible(),
        }

    def task_selected(self, name: str) -> bool:
        """ZH: 读取隐藏任务状态（desktopicon/changelanguage），供 [Icons]、摘要、语言交接共用。 EN: Read hidden task state (desktopicon/changelanguage) shared by [Icons], the summary and language handoff."""
        if name == "desktopicon":
            return bool(self.desktop_shortcut)
        if name == "changelanguage":
            return bool(self.change_language_task)
        raise KeyError("unknown task: " + str(name))

    def apply_silent_tasks(self, tasks) -> None:
        """ZH: 模拟静默 /TASKS=：默认两项均不勾选，仅列表中任务被选中。 EN: Simulate silent /TASKS=: both tasks default unchecked and only listed tasks are selected."""
        names = {str(t).strip() for t in (tasks or [])}
        self.desktop_shortcut = "desktopicon" in names
        self.change_language_task = "changelanguage" in names
        self._event("silent_tasks", desktop=self.desktop_shortcut, language=self.change_language_task)

    def options_page_layout(self, note_text, *, upgrade=None, short_note=None, font_scale=1.0):
        """ZH: 镜像选项页：原生顶部说明 + 原生独立 TNewCheckBox 布局；按 DPI 缩放计算左右安全边距与控件高度，说明与控件不重叠，极端文案回退短提示/紧凑布局。 EN: Mirror the options page: native top note + native independent TNewCheckBox layout; DPI-scaled safe side margins and control heights keep the note and controls from overlapping, with short-note/compact fallbacks for extreme copy."""
        upgrade = self.current_upgrade if upgrade is None else bool(upgrade)
        full_text = str(note_text or "").replace("%n", "\n")
        short_text = (str(short_note) if short_note is not None else full_text).replace("%n", "\n")
        scale = max(0.5, float(font_scale))

        def px(value):
            """ZH: 按 DPI 缩放设计单位到像素（取整）。 EN: Scale a design unit to pixels for DPI (rounded)."""
            return int(round(float(value) * scale))

        def compute(text, compact):
            """ZH: 计算一次布局并返回矩形；不修改状态，便于依次尝试完整/短提示/紧凑。 EN: Compute one layout and return rectangles without mutating state so full/short/compact variants can be tried in order."""
            page_w = px(self.PAGE_WIDTH)
            page_h = px(self.PAGE_HEIGHT)
            safe_left = px(self.SAFE_MARGIN_X)
            check_w = page_w - (safe_left * 2)
            lines = _wrapped_line_count(text, self.PAGE_WIDTH, 1.0)
            line_h = px(self.LABEL_LINE_HEIGHT)
            note_h = max(px(self.LABEL_LINE_HEIGHT), lines * line_h)
            group_h = 0 if compact else px(self.GROUP_HEIGHT)
            check_h = px(self.CHECKBOX_HEIGHT)
            gap_note_group = px(self.COMPACT_GAP_NOTE_GROUP if compact else self.GAP_NOTE_GROUP)
            gap_group_check = 0 if compact else px(self.GAP_GROUP_CHECK)
            gap_checks = px(self.COMPACT_GAP_CHECKS if compact else self.GAP_BETWEEN_CHECKS)
            group_top = note_h + gap_note_group
            desktop_top = group_top if compact else group_top + group_h + gap_group_check
            language_top = desktop_top + check_h + gap_checks
            bottom = language_top + check_h if upgrade else desktop_top + check_h
            overflow = (desktop_top < note_h) or (bottom + px(self.BOTTOM_MARGIN) > page_h)
            return {
                "parent_width": page_w,
                "parent_height": page_h,
                "note_rect": {"x": 0, "y": 0, "w": page_w, "h": note_h},
                "group_rect": {"x": safe_left, "y": group_top, "w": check_w, "h": group_h},
                "group_visible": not compact,
                "desktop_rect": {"x": safe_left, "y": desktop_top, "w": check_w, "h": check_h},
                "language_rect": {"x": safe_left, "y": language_top, "w": check_w, "h": check_h} if upgrade else None,
                "checkbox_height": check_h,
                "left_margin": safe_left,
                "right_margin": page_w - (safe_left + check_w),
                "bottom_margin": page_h - bottom,
                "note_lines": lines,
                "font_scale": scale,
                "upgrade": upgrade,
                "compact_used": bool(compact),
                "fallback_used": False,
                "overflow": bool(overflow),
            }

        layout = compute(full_text, False)
        if layout["overflow"]:
            layout = compute(short_text, False)
            layout["fallback_used"] = True
        if layout["overflow"]:
            layout = compute(short_text, True)
            layout["fallback_used"] = True
        return layout

    def ready_summary(self) -> dict:
        """ZH: 镜像 UpdateReadyMemo 的确定信息：按当前最终目录实时判断模式，快捷方式/语言读取同一任务状态；不显示未知旧版本或旧语言。 EN: Mirror the known facts of UpdateReadyMemo: mode is evaluated live from the current final folder and shortcut/language read the same task state; unknown old versions/languages are omitted."""
        if not self.wizard_initialized:
            raise RuntimeError("ready summary before InitializeWizard")
        dest = self.wizard_dir_value()
        upgrade = self._probe("ready_memo", self.app_dir)
        desktop = bool(self.desktop_shortcut)
        language_change = bool(upgrade and self.change_language_task)
        summary = {
            "target": dest,
            "upgrade": bool(upgrade),
            "mode": "upgrade" if upgrade else "fresh",
            "desktop": desktop,
            "shortcut": "start+desktop" if desktop else "start",
            "language": ("change" if language_change else "keep") if upgrade else "fresh",
            "language_change": language_change,
        }
        self._event("ready_memo", dir_ready=is_absolute_destination(dest), upgrade=bool(upgrade),
                    desktop=desktop, language=language_change)
        return summary

    @staticmethod
    def _file_round_nonce(path):
        "ZH: 读取协议文件本轮的 nonce；损坏/缺失返回空串，身份限定清理不会删除不可核对文件。 EN: Read the round nonce from a protocol file; corrupt/missing returns empty string so identity-scoped cleanup never deletes unverifiable files."
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            return str(doc.get("nonce") or "") if isinstance(doc, dict) else ""
        except Exception:
            return ""

    def _cleanup_close_files(self, pids, round_nonce=None):
        """ZH: 清理 request、共享 ack 及给定目标 PID 的 per-PID ack；`round_nonce` 给定时只删除 nonce 与本轮一致的文件，避免旧清理误删新请求/新回执；不删除无关文件，返回已删除路径。 EN: Remove the request, shared ack and per-PID acks for the given target PIDs; when `round_nonce` is given only files whose nonce equals this round are removed, so old cleanup cannot delete a new request/ack; unrelated files are never touched; return removed paths."""
        paths = [self.data_dir / CLOSE_REQUEST_NAME, self.data_dir / CLOSE_ACK_NAME]
        paths += [ack_pid_path(self.data_dir, pid) for pid in (pids or [])]
        removed = []
        for path in paths:
            try:
                if path.exists():
                    if round_nonce is not None and self._file_round_nonce(path) != str(round_nonce):
                        continue
                    path.unlink(); removed.append(str(path))
            except OSError:
                pass
        return removed

    def _write_ack_for_instance(self, inst, status, reason, request_doc):
        """ZH: app 替身写 ack：先写 per-PID 再镜像共享（其他实例可能覆盖共享）；可选 shared_pid_override 模拟错 PID 共享。 EN: App double writes acks: per-PID first then shared mirror (other instances may overwrite shared); optional shared_pid_override simulates a wrong-PID shared ack."""
        requested = request_doc["requested_utc"]
        acked = utc_now_iso()
        if acked < requested:
            acked = requested
        doc = build_close_ack(self.app_dir, inst.pid, request_doc["nonce"], status, reason, acked_utc=acked)
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        if inst.write_per_pid:
            ack_pid_path(self.data_dir, inst.pid).write_text(text, encoding="utf-8")
        if inst.mirror_shared and getattr(inst, "protocol", "legacy") == "new":
            shared = dict(doc)
            if inst.shared_pid_override is not None:
                shared["pid"] = int(inst.shared_pid_override)
            (self.data_dir / CLOSE_ACK_NAME).write_text(json.dumps(shared, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        return doc

    def _simulate_app_tick(self, matched, request_doc, tick):
        """ZH: 按 tick 模拟新协议实例：waiting 先写，最终 exiting/declined 按延迟写；exiting 后按 exit_delay_ticks 退出（stuck 永不退）；多实例依次镜像共享以模拟覆盖。 EN: Simulate new-protocol instances by tick: waiting first, final exiting/declined after a delay; exiting exits after exit_delay_ticks (stuck never exits); multiple instances mirror shared in order to simulate overwrite."""
        written = []
        for inst in matched:
            if getattr(inst, "protocol", "legacy") != "new":
                continue
            if inst.waiting and (not inst._waiting_sent) and tick >= int(inst.waiting_tick) and inst.running:
                written.append(("waiting", inst.pid, self._write_ack_for_instance(inst, "waiting", "", request_doc)))
                inst._waiting_sent = True
            if (not inst._final_sent) and inst.response in ("exiting", "declined") and tick >= int(inst.final_delay_ticks) and inst.running:
                reason = inst.reason if inst.response == "declined" else ""
                written.append((inst.response, inst.pid, self._write_ack_for_instance(inst, inst.response, reason, request_doc)))
                inst._final_sent = True
                if inst.response == "exiting" and not inst.stuck_after_ack:
                    inst._exit_tick = tick + max(0, int(inst.exit_delay_ticks))
            if inst.response == "exiting" and (not inst.stuck_after_ack) and inst._exit_tick is not None and tick >= inst._exit_tick:
                inst.running = False
        return written

    def _observe_acks(self, matched, pids, request_doc):
        """ZH: 安装器视角读取 ack：每个目标 PID 优先 per-PID，缺失/无效才回退共享；共享与 per-PID 的 pid 均须等于目标 PID，且严格校验 nonce/目录/时间/reason。 EN: Installer view of acks: each target PID prefers per-PID and falls back to shared only when absent/invalid; both must carry the target PID and pass strict nonce/folder/time/reason checks."""
        observed = []
        for pid in pids:
            doc = None; source = None
            per = ack_pid_path(self.data_dir, pid)
            if per.is_file():
                try:
                    cand = parse_close_ack(per.read_text(encoding="utf-8-sig"))
                except OSError:
                    cand = None
                if ack_matches(cand, request_doc["nonce"], self.app_dir, request_doc["requested_utc"], pids) and cand.get("pid") == pid:
                    doc, source = cand, "per-pid"
            if doc is None:
                shared = self.data_dir / CLOSE_ACK_NAME
                if shared.is_file():
                    try:
                        cand = parse_close_ack(shared.read_text(encoding="utf-8-sig"))
                    except OSError:
                        cand = None
                    if ack_matches(cand, request_doc["nonce"], self.app_dir, request_doc["requested_utc"], pids) and cand.get("pid") == pid:
                        doc, source = cand, "shared"
            if doc is not None:
                observed.append({"pid": pid, "source": source, "doc": doc})
        return observed

    def deliver_late_app_acks(self, request_doc=None, *, tick=None):
        """ZH: 模拟安装器已返回后 app 才写最终 ack（验证迟到 ack 被忽略、重试新 nonce 清理旧文件）；不改变既有安装器结果。 EN: Simulate the app writing its final ack after the installer already returned (to verify late acks are ignored and retries use a new nonce/cleanup); does not change the recorded installer result."""
        if request_doc is None:
            request_doc = self.close_trace.get("request_doc")
        matched = self._matching_instances()
        if not request_doc or not matched:
            return []
        if tick is None:
            tick = max([int(getattr(i, "final_delay_ticks", 2)) for i in matched] + [CLOSE_MAX_WAIT_TICKS + 1])
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self._simulate_app_tick(matched, request_doc, tick)

    def _run_process_query_gate(self, retry_decision="cancel") -> dict:
        """ZH: 镜像 PrepareToInstall 的占用查询与异常门控：查询抛异常/失败/结果不一致时绝不当作空闲，返回可重试或取消的阻断结果；静默直接阻断，重试可再次查询，耗尽后阻断。 EN: Mirror the occupancy-query and exception gate of PrepareToInstall: an exception, failure or inconsistent result is never treated as idle and returns a blocking Retry/Cancel outcome; silent blocks immediately, Retry queries again, and exhaustion blocks."""
        attempts = 0
        dialog_key = "CloseCheckUnavailable"
        error_code = 0
        error_kind = "api"
        exc_text = None
        while True:
            attempts += 1
            try:
                q = self.process_query()
                if isinstance(q, dict):
                    q_ok = bool(q.get("ok"))
                    error_code = int(q.get("error_code") or 0)
                    error_kind = str(q.get("error_kind") or ("none" if q_ok else "api"))
                    exc_text = q.get("exception")
                else:
                    q_ok = bool(getattr(q, "ok", False))
                    error_code = int(getattr(q, "error_code", 0) or 0)
                    error_kind = str(getattr(q, "error_kind", "") or ("none" if q_ok else "api"))
                    exc_text = getattr(q, "exception", None)
            except Exception as exc:
                q_ok = False
                error_code = RM_QUERY_EXCEPTION_CODE
                error_kind = "exception"
                exc_text = type(exc).__name__ + ": " + str(exc)
            self.last_process_query = {"ok": q_ok, "error_code": error_code, "error_kind": error_kind, "exception": exc_text, "attempts": attempts}
            if q_ok:
                return {"ok": True, "attempts": attempts}
            dialog_key = close_check_message_key(error_code, error_kind)
            self._log_close("close_check failed kind=" + (error_kind or "api"))
            if (not self.silent) and retry_decision == "retry" and attempts < MAX_CLOSE_ATTEMPTS:
                continue
            self.blocked = True
            if self.silent:
                final_key, result_name, retry_prompt, can_retry = dialog_key, "close_check_failed", False, False
            elif retry_decision == "retry":
                final_key, result_name, retry_prompt, can_retry = "CloseFailedTimeout", "attempts_exhausted", True, False
            else:
                final_key, result_name, retry_prompt, can_retry = "InstallCancelledByUser", "cancelled_by_user", True, True
            result = {"ok": False, "result": result_name, "running": len(self._matching_instances()),
                      "consent_asked": False, "legacy_close_used": False, "retry_prompt": retry_prompt,
                      "can_retry": can_retry, "dialog_message_key": dialog_key, "message_key": final_key,
                      "attempts": attempts, "error_code": error_code, "error_kind": error_kind or "api",
                      "exception": exc_text, "blocked": True, "request": None, "ack": None, "ticks": 0}
            self.prepare_result = result
            return result

    def prepare_to_install(self, *, consent=True, retry_decision="cancel") -> dict:
        """ZH: 镜像 PrepareToInstall：目标目录 RM 精确匹配；写 request（多 PID、同一 requested_utc）→ 250ms 轮询 per-PID/共享 ack 与 RM；waiting/exiting 确认新协议并有界等待 45s；declined 立即中止；仅 8s 无 waiting/exiting 时按版本确认 legacy（<=1.3.0），未知/不可解析/>1.3.0 为 UNCONFIRMED；仅 confirmed legacy 交互提醒/允许取消/授权后非强制 RmShutdown；静默不关闭旧版；超时/未确认/取消/重试/迟到 ack 按冻结协议处理。 EN: Mirror PrepareToInstall: Restart Manager matches only the target folder; write request (all PIDs, one requested_utc) then poll per-PID/shared acks and RM every 250ms; waiting/exiting confirms the new protocol and bounds the wait to 45s; declined aborts immediately; only with no waiting/exiting by 8s does the version gate confirm legacy (<=1.3.0), while unknown/unreadable/>1.3.0 is UNCONFIRMED; only confirmed legacy gets interactive save warning/cancel/non-forced RmShutdown after consent; silent never closes legacy; timeout/unconfirmed/cancel/retry/late acks follow the frozen protocol."""
        self._log_close("prepare_install start silent=%d" % (1 if self.silent else 0))
        self.consent_asked = False
        self.blocked = False
        self.prepare_result = None
        self.close_trace = {}
        self._cleanup_close_files([])
        last_nonce = None
        if self.process_query is not None:
            gate = self._run_process_query_gate(retry_decision)
            if not gate.get("ok"):
                return gate
        matched = self._matching_instances()
        if not matched:
            self._log_close("prepare_install running=0")
            result = {"ok": True, "result": "proceed", "running": 0, "consent_asked": False,
                      "legacy_close_used": False, "retry_prompt": False, "request": None, "ack": None,
                      "attempts": 0, "ticks": 0}
            self.prepare_result = result
            return result
        self._log_close("prepare_install running=%d" % len(matched))
        attempts_trace = []
        final_result = None
        for attempt in range(1, MAX_CLOSE_ATTEMPTS + 1):
            if attempt > 1:
                self._cleanup_close_files([inst.pid for inst in matched], round_nonce=last_nonce)
                for inst in self._matching_instances():
                    if getattr(inst, "exit_on_retry", False):
                        inst.running = False
                matched = self._matching_instances()
                if not matched:
                    self._log_close("prepare_install running=0 retry=1")
                    self._cleanup_close_files([], round_nonce=last_nonce)
                    final_result = {"ok": True, "result": "proceed", "running": 0,
                                    "consent_asked": self.consent_asked, "legacy_close_used": False,
                                    "retry_prompt": False, "request": None, "ack": None,
                                    "attempts": attempt - 1, "ticks": 0}
                    break
            pids = [inst.pid for inst in matched]
            for inst in matched:
                if inst.running:
                    inst._waiting_sent = False
                    inst._final_sent = False
                    inst._exit_tick = None
            if last_nonce is not None:
                self._cleanup_close_files(pids, round_nonce=last_nonce)
            nonce = uuid.uuid4().hex
            requested_utc = utc_now_iso()
            request_doc = build_close_request(self.app_dir, pids, nonce, requested_utc=requested_utc)
            last_nonce = nonce
            request_text = json.dumps(request_doc, ensure_ascii=False, separators=(",", ":"))
            request_path = self.data_dir / CLOSE_REQUEST_NAME
            attempt_trace = {"attempt": attempt, "pids": pids, "request_doc": request_doc,
                             "request_text": request_text,
                             "per_pid_acks": [str(ack_pid_path(self.data_dir, p)) for p in pids],
                             "seen_statuses": [], "ack_sources": [], "observed_acks": [],
                             "legacy_version_state": None, "ticks": 0, "outcome": None,
                             "consent_asked": False, "legacy_close_used": False, "retry_prompt": False}
            try:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                request_path.write_text(request_text, encoding="utf-8")
            except OSError as exc:
                self._log_close("prepare_install result=request_failed")
                attempt_trace["outcome"] = "request_write_failed"; attempt_trace["error"] = str(exc)
                attempts_trace.append(attempt_trace)
                final_result = {"ok": False, "result": "request_write_failed", "running": len(matched),
                                "consent_asked": self.consent_asked, "legacy_close_used": False,
                                "retry_prompt": False, "request": request_doc, "ack": None,
                                "attempts": attempt, "ticks": 0}
                break
            self._log_close("close_request written")
            seen_waiting = False; seen_exiting = False; seen_protocol = False
            last_ack = None; outcome = None; ticks = 0; legacy_state = None
            for tick in range(1, CLOSE_MAX_WAIT_TICKS + 1):
                ticks = tick
                self._simulate_app_tick(matched, request_doc, tick)
                for observed in self._observe_acks(matched, pids, request_doc):
                    doc = observed["doc"]; src = observed["source"]; pid = observed["pid"]
                    status = doc["status"]
                    if status not in attempt_trace["seen_statuses"]:
                        attempt_trace["seen_statuses"].append(status)
                    if src not in attempt_trace["ack_sources"]:
                        attempt_trace["ack_sources"].append(src)
                    last_ack = doc
                    attempt_trace["observed_acks"].append({"tick": tick, "pid": pid, "source": src, "status": status})
                    if status == "declined":
                        self._log_close("close_ack status=declined src=" + src)
                        outcome = "declined"
                        break
                    if status == "waiting":
                        seen_protocol = True
                        if not seen_waiting:
                            seen_waiting = True; self._log_close("close_ack status=waiting src=" + src)
                    elif status == "exiting":
                        seen_protocol = True
                        if not seen_exiting:
                            seen_exiting = True; self._log_close("close_ack status=exiting src=" + src)
                if outcome == "declined":
                    break
                if not any(inst.running for inst in matched):
                    self._log_close("close_wait result=exited")
                    outcome = "exited"
                    break
                if (not seen_protocol) and tick >= CLOSE_ACK_GRACE_TICKS:
                    states = [legacy_version_state(inst.version) for inst in matched if inst.running]
                    if states and all(s == "confirmed_legacy" for s in states):
                        legacy_state = "confirmed_legacy"
                        self._log_close("legacy_version state=confirmed")
                        outcome = "confirmed_legacy"
                    else:
                        legacy_state = "newer" if any(s == "newer" for s in states) else "unknown"
                        self._log_close("legacy_version state=" + ("newer" if legacy_state == "newer" else "unknown"))
                        outcome = "unconfirmed"
                    attempt_trace["legacy_version_state"] = legacy_state
                    break
            if outcome is None:
                if seen_protocol:
                    self._log_close("close_wait result=timeout")
                    outcome = "timeout"
                else:
                    self._log_close("close_ack status=none")
                    outcome = "unconfirmed"
            self._cleanup_close_files(pids, round_nonce=nonce)
            attempt_trace["ticks"] = ticks
            attempt_trace["outcome"] = outcome
            attempt_trace["ack"] = last_ack
            attempt_trace["seen_waiting"] = seen_waiting
            attempt_trace["seen_exiting"] = seen_exiting
            attempt_trace["seen_protocol"] = seen_protocol
            attempts_trace.append(attempt_trace)
            self._log_close("prepare_install attempt=%d outcome=%s ticks=%d" % (attempt, outcome, ticks))
            if outcome == "exited":
                self._log_close("prepare_install result=protocol_exited")
                final_result = {"ok": True, "result": "exited", "running": 0,
                                "consent_asked": self.consent_asked, "legacy_close_used": False,
                                "retry_prompt": False, "request": request_doc, "ack": last_ack,
                                "attempts": attempt, "ticks": ticks, "legacy_version_state": legacy_state}
                break
            if outcome == "declined":
                self._log_close("prepare_install result=declined")
                final_result = {"ok": False, "result": "declined", "running": len([i for i in matched if i.running]),
                                "consent_asked": self.consent_asked, "legacy_close_used": False,
                                "retry_prompt": False, "request": request_doc, "ack": last_ack,
                                "attempts": attempt, "ticks": ticks, "legacy_version_state": None}
                break
            if outcome == "unconfirmed":
                self._log_close("prepare_install result=unconfirmed")
                if (not self.silent) and retry_decision == "retry" and attempt < MAX_CLOSE_ATTEMPTS:
                    continue
                final_result = {"ok": False, "result": "unconfirmed", "running": len([i for i in matched if i.running]),
                                "consent_asked": self.consent_asked, "legacy_close_used": False,
                                "retry_prompt": bool(not self.silent), "request": request_doc, "ack": last_ack,
                                "attempts": attempt, "ticks": ticks, "legacy_version_state": legacy_state}
                break
            if outcome == "timeout":
                self._log_close("prepare_install result=timeout")
                if (not self.silent) and retry_decision == "retry" and attempt < MAX_CLOSE_ATTEMPTS:
                    continue
                final_result = {"ok": False, "result": "timeout", "running": len([i for i in matched if i.running]),
                                "consent_asked": self.consent_asked, "legacy_close_used": False,
                                "retry_prompt": bool(not self.silent), "request": request_doc, "ack": last_ack,
                                "attempts": attempt, "ticks": ticks, "legacy_version_state": legacy_state}
                break
            self._log_close("prepare_install legacy_confirmed=1")
            if self.silent:
                self._log_close("prepare_install result=silent_legacy_blocked")
                final_result = {"ok": False, "result": "silent_legacy_blocked", "running": len([i for i in matched if i.running]),
                                "consent_asked": False, "legacy_close_used": False, "retry_prompt": False,
                                "request": request_doc, "ack": last_ack, "attempts": attempt, "ticks": ticks,
                                "legacy_version_state": legacy_state}
                break
            self.consent_asked = True
            attempt_trace["consent_asked"] = True
            if not consent:
                self._log_close("close_consent ok=0")
                final_result = {"ok": False, "result": "cancelled_by_user", "running": len([i for i in matched if i.running]),
                                "consent_asked": True, "legacy_close_used": False, "retry_prompt": False,
                                "request": request_doc, "ack": last_ack, "attempts": attempt, "ticks": ticks,
                                "legacy_version_state": legacy_state}
                break
            self._log_close("close_consent ok=1")
            self._log_close("legacy_close requested")
            attempt_trace["legacy_close_used"] = True
            for inst in matched:
                if inst.running and inst.closes_on_legacy:
                    inst.running = False
            self._cleanup_close_files(pids, round_nonce=nonce)
            still = [inst for inst in matched if inst.running]
            if not still:
                self._log_close("legacy_close result=exited")
                self._log_close("prepare_install result=legacy_exited")
                final_result = {"ok": True, "result": "legacy_exited", "running": 0,
                                "consent_asked": True, "legacy_close_used": True, "retry_prompt": False,
                                "request": request_doc, "ack": last_ack, "attempts": attempt, "ticks": ticks,
                                "legacy_version_state": legacy_state}
                break
            self._log_close("legacy_close result=timeout")
            if retry_decision == "retry" and attempt < MAX_CLOSE_ATTEMPTS:
                continue
            final_result = {"ok": False, "result": "legacy_timeout", "running": len(still),
                            "consent_asked": True, "legacy_close_used": True, "retry_prompt": True,
                            "request": request_doc, "ack": last_ack, "attempts": attempt, "ticks": ticks,
                            "legacy_version_state": legacy_state}
            break
        if final_result is None:
            self._log_close("prepare_install attempts_exhausted")
            final_result = {"ok": False, "result": "attempts_exhausted", "running": len(self._matching_instances()),
                            "consent_asked": self.consent_asked, "legacy_close_used": False, "retry_prompt": True,
                            "request": None, "ack": None, "attempts": len(attempts_trace), "ticks": 0}
        if last_nonce is not None:
            self._cleanup_close_files([], round_nonce=last_nonce)
        final_result["ok"] = bool(final_result.get("ok"))
        self.blocked = not final_result["ok"]
        self.close_trace = {
            "matched_pids": [inst.pid for inst in self.instances if normalize_destination(inst.app_dir).casefold() == normalize_destination(self.app_dir).casefold()],
            "matched_dirs": sorted({normalize_destination(inst.app_dir) for inst in self.instances if normalize_destination(inst.app_dir).casefold() == normalize_destination(self.app_dir).casefold()}),
            "attempts": attempts_trace,
            "request_doc": final_result.get("request"),
            "ack_doc": final_result.get("ack"),
            "ack_text": json.dumps(final_result.get("ack"), ensure_ascii=False, separators=(",", ":")) if final_result.get("ack") else "",
            "request_path": str(self.data_dir / CLOSE_REQUEST_NAME),
            "ack_path": str(self.data_dir / CLOSE_ACK_NAME),
            "legacy_close_used": bool(final_result.get("legacy_close_used")),
            "legacy_close_forced": False,
            "other_instances_running": [inst.pid for inst in self.instances if inst.running and normalize_destination(inst.app_dir).casefold() != normalize_destination(self.app_dir).casefold()],
        }
        final_result["trace"] = self.close_trace
        self._log_close("prepare_install result=" + final_result["result"])
        self.prepare_result = final_result
        return final_result
    def finished_page_layout(self, *, normal_completion=True, needs_restart=False, upgrade=False,
                             desktop_shortcut=False, fresh_body="", fresh_start_body="",
                             upgrade_body="", font_scale=1.0):
        """ZH: 镜像完成页仅在正常完成时覆盖成功正文、按任务选择是否提桌面快捷方式，并移动启动复选框所在列表保持底部锚定；返回矩形与是否回退。 EN: Mirror the finished page overriding the success body only on normal completion, mentioning the desktop shortcut only when selected, and shifting the launch-checkbox list with bottom anchoring; return rectangles and fallback state."""
        native = {
            "customized": False, "body": "", "fallback_used": False,
            "restart_prompt_preserved": bool(needs_restart),
            "label_rect": {"x": 176, "y": self.FINISHED_LABEL_TOP, "w": self.FINISHED_LABEL_WIDTH, "h": 53},
            "runlist_rect": {"x": 176, "y": self.FINISHED_RUNLIST_BASE_TOP, "w": self.FINISHED_LABEL_WIDTH,
                             "h": self.FINISHED_RUNLIST_BASE_HEIGHT},
            "parent_height": self.FINISHED_PARENT_HEIGHT,
            "launch_checkbox_visible": bool(normal_completion and not needs_restart),
        }
        if (not normal_completion) or needs_restart:
            return native
        body = upgrade_body if upgrade else (fresh_body if desktop_shortcut else fresh_start_body)
        scale = max(0.5, float(font_scale))
        lines = _wrapped_line_count(body, self.FINISHED_LABEL_WIDTH, scale)
        line_h = max(17, int(math.ceil(17 * scale)))
        label_h = lines * line_h
        label_bottom = self.FINISHED_LABEL_TOP + label_h
        new_run_top = label_bottom
        new_run_h = self.FINISHED_RUNLIST_BASE_HEIGHT - (new_run_top - self.FINISHED_RUNLIST_BASE_TOP)
        fallback = (new_run_h < self.FINISHED_MIN_RUNLIST_HEIGHT or
                    new_run_top < label_bottom or
                    new_run_top + new_run_h > self.FINISHED_PARENT_HEIGHT)
        if fallback:
            return native
        return {
            "customized": True, "body": body, "fallback_used": False,
            "restart_prompt_preserved": False,
            "label_rect": {"x": 176, "y": self.FINISHED_LABEL_TOP, "w": self.FINISHED_LABEL_WIDTH, "h": label_h},
            "runlist_rect": {"x": 176, "y": new_run_top, "w": self.FINISHED_LABEL_WIDTH, "h": new_run_h},
            "parent_height": self.FINISHED_PARENT_HEIGHT,
            "launch_checkbox_visible": True,
            "launch_checkbox_top": new_run_top,
            "font_scale": scale,
        }

    def cancel(self) -> None:
        """ZH: 在开始复制前的取消：不写语言文件、不动数据目录；安装中途取消的残余文件由 Inno 原生处理。 EN: Cancel before copying: write no language file and leave the data directory untouched; mid-copy cancel residue is handled natively by Inno."""
        self.cancelled = True

    def ss_install(self):
        """ZH: 镜像 ssInstall：若旧实例未处理/仍有目标实例/PrepareToInstall 被阻断则报错；否则按最终目录冻结升级身份。 EN: Mirror ssInstall: raise if running instances were not handled or the target is still active/blocked; otherwise freeze upgrade identity from the final folder."""
        if self.cancelled:
            return
        if self.blocked:
            raise RuntimeError("PrepareToInstall did not allow installation")
        active = self._matching_instances()
        if active:
            raise RuntimeError("running target instances were not handled before ssInstall: " + ",".join(str(i.pid) for i in active))
        self.frozen_upgrade = self._probe("ss_install", self.app_dir)
        self.upgrade_state_frozen = True
        self._event("freeze", upgrade=bool(self.frozen_upgrade), dir_ready=is_absolute_destination(self.app_dir))

    def copy_payload(self):
        """ZH: 模拟复制候选负载；目标路径是文件、无法创建目录或旧实例仍在时抛出 OSError/RuntimeError。 EN: Model copying the payload; raises OSError/RuntimeError when the destination is a file, cannot be created or a target instance is still running."""
        if self.cancelled:
            return
        if self.blocked:
            raise RuntimeError("PrepareToInstall did not allow installation")
        active = self._matching_instances()
        if active:
            raise RuntimeError("running target instances must not be overwritten: " + ",".join(str(i.pid) for i in active))
        self.app_dir.mkdir(parents=True, exist_ok=True)
        (self.app_dir / "ArrayReader.exe").write_bytes(b"MZ fixture")
        self.copied = True

    def language_code(self) -> str:
        """ZH: 安装向导语言映射为应用语言代码。 EN: Map the setup language to the application language code."""
        return "zh-CN" if self.active_language == "chinesesimplified" else "en-US"

    def _try_write(self, name: str):
        """ZH: 模拟语言交接写盘：失败记录警告并继续，不崩溃、不改其他设置。 EN: Model language-handoff write: record a warning and continue on failure without crashing or touching other settings."""
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / name).write_text(self.language_code() + "\r\n", encoding="utf-8")
            self.writes.append(name)
        except OSError as exc:
            self.warnings.append(name + ": " + str(exc))

    def ss_post_install(self):
        """ZH: 安装后仅按冻结状态写语言交接文件；普通升级/静默默认不写，显式改语言才写一次性 override。 EN: After install only language handoff files are written from the frozen state; ordinary upgrade/silent writes nothing and only the explicit change-language choice writes a one-shot override."""
        if self.cancelled:
            return
        if self.blocked:
            raise RuntimeError("PrepareToInstall did not allow installation")
        if (not self.upgrade_state_frozen) or (self.frozen_upgrade is None):
            raise RuntimeError("ssInstall did not run before ssPostInstall")
        if not self.frozen_upgrade:
            self._try_write("install_language.txt")
        if self.frozen_upgrade and self.change_language_task:
            self._try_write("language_override.txt")
        if not self.writes:
            self._event("language_handoff", writes=0)
        if self.copied:
            self.completed = True


# ---------------------------------------------------------------------------
# Workbench-05 software update preference page and one-shot handoff model
# ZH: 工作台05 软件更新偏好页与一次性交接状态模型（不执行安装）
# ---------------------------------------------------------------------------
UPDATE_MODES = ("manual", "check_startup", "download_ask", "update_on_exit")
UPDATE_HANDOFF_NAME = "update_preference_handoff.json"
UPDATE_HANDOFF_KIND = "arrayreader.update.preference_handoff"
UPDATE_HANDOFF_SCHEMA = 1
UPDATE_HANDOFF_KEYS = ("schema", "kind", "mode", "allow_network", "explicit", "one_shot", "created_utc")
UPDATE_PAGE_DESIGN_WIDTH = 417
UPDATE_PAGE_DESIGN_HEIGHT = 237
UPDATE_DEFAULT_MODE = "manual"
UPDATE_DEFAULT_NETWORK = False


class UpdatePreferenceFlow:
    """ZH: 镜像 ArrayReader.iss 的软件更新页：四档原生单选、手动联网、升级保留/更改、ssInstall 冻结、ssPostInstall 一次性交接、静默/取消/失败不写；不执行安装、不写 settings.ini。
    EN: Mirror of the ArrayReader.iss software update page: four native radios, manual network, upgrade keep/change, ssInstall freezing, ssPostInstall one-shot handoff, and silent/cancel/failure no-write; never installs and never writes settings.ini."""

    MODES = UPDATE_MODES
    HANDOFF_NAME = UPDATE_HANDOFF_NAME
    HANDOFF_KIND = UPDATE_HANDOFF_KIND
    HANDOFF_SCHEMA = UPDATE_HANDOFF_SCHEMA

    def __init__(self, data_dir, *, existing=False, silent=False, exit_auto_available=False, now_fn=None):
        """ZH: existing 表示初始目录是否已有安装；页面进入时按实际目录重算。 EN: existing is the initial upgrade identity; entering the page re-evaluates the real folder."""
        self.data_dir = Path(data_dir)
        self.existing_input = bool(existing)
        self.silent = bool(silent)
        self.exit_auto_available = bool(exit_auto_available)
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc).timestamp())
        self.mode = UPDATE_DEFAULT_MODE
        self.manual_net = UPDATE_DEFAULT_NETWORK
        self.change_choice = False
        self.page_initialized = False
        self.last_dest = ""
        self.existing_at_page = self.existing_input
        self.events = []
        self.probe_events = []
        self.warnings = []
        self.writes = []
        self.settings_writes = []
        self.frozen = None
        self.cancelled = False
        self.copied = False
        self.completed = False
        self.handoff_doc = None
        self.handoff_created_utc = ""

    # ---- page state -------------------------------------------------------
    def visible_pages(self):
        """ZH: 交互向导页序；静默无交互页。 EN: Interactive page order; silent has no interactive pages."""
        if self.silent:
            return []
        return ["language", "welcome", "select_dir", "select_tasks", "update_policy", "ready", "installing", "finished"]

    @property
    def group_enabled(self):
        """ZH: 新装始终可选；升级只有勾选“更改更新方式”后才可选。 EN: Always selectable on fresh installs; on upgrades only after Change update settings is checked."""
        return (not self.existing_at_page) or self.change_choice

    @property
    def allow_network(self):
        """ZH: 自动三档隐含联网；手动档仅由独立复选框授权。 EN: Automatic modes imply network; manual is authorised only by the separate checkbox."""
        return bool((self.mode != "manual") or self.manual_net)

    def enter_page(self, dest, existing=None):
        """ZH: 镜像 CurPageChanged(更新页)：按当前目录重算升级身份；改目录或新装/升级身份变化时回到该身份默认值。 EN: Mirror CurPageChanged(update page): re-evaluate upgrade identity from the current folder; a folder or fresh/upgrade change resets to that identity's default."""
        if self.silent:
            raise RuntimeError("silent install has no interactive update page")
        ex = directory_has_installation(dest) if existing is None else bool(existing)
        norm = normalize_destination(dest)
        dest_changed = bool(self.last_dest) and norm.casefold() != self.last_dest.casefold()
        if (not self.page_initialized) or dest_changed or ex != self.existing_at_page:
            self.mode = UPDATE_DEFAULT_MODE
            self.manual_net = UPDATE_DEFAULT_NETWORK
            self.change_choice = False
        self.last_dest = norm
        self.existing_at_page = ex
        self.page_initialized = True
        self.probe_events.append(("update_page", norm))
        snap = self.page_snapshot()
        self.events.append(("update_page", {"upgrade": ex, "change": self.change_choice, "mode": self.mode, "network": self.allow_network}))
        return snap

    def _require_page(self):
        if self.silent or not self.page_initialized:
            raise RuntimeError("update page is not interactive/initialized")

    def select_mode(self, mode):
        """ZH: 原生单选点击；模式4仅测试构建可用；升级未勾选“更改更新方式”时不可选。 EN: Native radio click; mode 4 is available only in test builds, and upgrades cannot select until Change update settings is checked."""
        self._require_page()
        if mode not in UPDATE_MODES:
            raise ValueError("unknown update mode: " + str(mode))
        if mode == "update_on_exit" and not self.exit_auto_available:
            raise ValueError("update_on_exit is not enabled in this build")
        if not self.group_enabled:
            raise RuntimeError("update mode group is disabled until Change update settings is checked")
        self.mode = mode
        self.events.append(("select_mode", {"mode": mode, "network": self.allow_network}))
        return self.page_snapshot()

    def set_manual_net(self, checked):
        """ZH: 手动档“仅点击检查时联网”复选框；自动档/禁用组不可见不可操作。 EN: Manual-mode Check-now network checkbox; hidden/disabled for automatic modes and disabled groups."""
        self._require_page()
        if not (self.group_enabled and self.mode == "manual"):
            raise RuntimeError("manual network checkbox is not interactive")
        self.manual_net = bool(checked)
        self.events.append(("manual_net", {"checked": self.manual_net, "network": self.allow_network}))
        return self.page_snapshot()

    def set_change_choice(self, checked):
        """ZH: 升级页“更改更新方式”；仅已有安装目录可用；勾选后保留默认手动档供用户再选。 EN: Upgrade Change update settings checkbox; only meaningful for an existing install and defaults to manual when checked."""
        self._require_page()
        if not self.existing_at_page:
            self.change_choice = False
            self.events.append(("change_update", {"checked": False, "blocked": True}))
            return self.page_snapshot()
        self.change_choice = bool(checked)
        self.events.append(("change_update", {"checked": self.change_choice}))
        return self.page_snapshot()

    def page_snapshot(self):
        """ZH: 原生控件与摘要共享的单一状态快照。 EN: Single state snapshot shared by native controls and the ready summary."""
        return {
            "existing": bool(self.existing_at_page),
            "change_choice": bool(self.change_choice),
            "group_enabled": self.group_enabled,
            "mode": self.mode,
            "mode4_enabled": bool(self.group_enabled and self.exit_auto_available),
            "manual_net": bool(self.manual_net),
            "allow_network": self.allow_network,
            "manual_net_visible": bool(self.group_enabled and self.mode == "manual"),
            "keep_note_visible": bool(self.existing_at_page and not self.change_choice),
            "hint_visible": bool(self.group_enabled),
            "summary_key": self.summary_key(),
            "summary_message_key": self.summary_message_key(),
        }

    def summary_key(self):
        """ZH: 摘要/交接的最终语义键。 EN: Final semantic key for summary/handoff."""
        if self.existing_at_page and not self.change_choice:
            return "keep"
        mode = self.mode
        if mode == "update_on_exit" and not self.exit_auto_available:
            mode = "download_ask"
        if mode == "manual":
            return "manual_online" if self.manual_net else "manual_offline"
        return mode

    def summary_message_key(self):
        """ZH: 摘要在 .iss 中使用的 CustomMessage 键。 EN: CustomMessage key used by the .iss ready summary."""
        return {
            "keep": "SummaryUpdateKeep",
            "manual_offline": "SummaryUpdateManualOffline",
            "manual_online": "SummaryUpdateManualOnline",
            "check_startup": "SummaryUpdateCheckStartup",
            "download_ask": "SummaryUpdateDownloadAsk",
            "update_on_exit": "SummaryUpdateUpdateOnExit",
        }[self.summary_key()]

    # ---- ssInstall / ssPostInstall ---------------------------------------
    def freeze(self):
        """ZH: 镜像 FreezeUpdatePolicySelection：静默/升级未勾选/新装默认手动离线均不写；其余冻结明确选择。 EN: Mirror FreezeUpdatePolicySelection: silent/unchanged upgrade/fresh manual-offline default never write; all other explicit choices are frozen."""
        mode = self.mode
        allow = bool((mode != "manual") or self.manual_net)
        if mode == "update_on_exit" and not self.exit_auto_available:
            mode = "download_ask"
            allow = True
        write = False
        explicit = False
        if not self.silent:
            if self.existing_at_page:
                if self.change_choice:
                    write = True
                    explicit = True
            else:
                if (mode != "manual") or self.manual_net:
                    write = True
                    explicit = True
        self.frozen = {"mode": mode, "allow_network": allow, "write": write, "explicit": explicit,
                       "upgrade": bool(self.existing_at_page), "silent": self.silent}
        self.events.append(("freeze", dict(self.frozen)))
        return dict(self.frozen)

    def build_handoff_doc(self, created_utc=None):
        """ZH: 由冻结选择构造白名单文档；无需写入时返回 None。 EN: Build the whitelisted document from the frozen choice; None when nothing must be written."""
        if not self.frozen or not self.frozen.get("write"):
            return None
        created = created_utc or _model_utc_text(self.now_fn())
        return {
            "schema": UPDATE_HANDOFF_SCHEMA,
            "kind": UPDATE_HANDOFF_KIND,
            "mode": self.frozen["mode"],
            "allow_network": bool(self.frozen["allow_network"]),
            "explicit": True,
            "one_shot": True,
            "created_utc": created,
        }

    def post_install(self, *, cancelled=False, copied=True, write_fail=False):
        """ZH: 镜像 ssPostInstall 的更新交接：仅在成功复制后且冻结 write=True 时原子写入；失败/取消/静默/无改动不写；写盘失败只警告不抛错、不留半写与临时文件。 EN: Mirror ssPostInstall handoff: atomically write only after a successful copy and frozen write=True; failure/cancel/silent/no-change never write; a write failure only warns (no throw, no partial/temp files)."""
        self.cancelled = bool(cancelled)
        self.copied = bool(copied)
        if self.cancelled or not self.copied:
            self.completed = False
            self.events.append(("post_install", {"written": False, "reason": "cancelled" if self.cancelled else "not_copied"}))
            return None
        if self.frozen is None:
            raise RuntimeError("ssInstall did not freeze the update policy before ssPostInstall")
        self.completed = True
        if not self.frozen.get("write"):
            self.events.append(("post_install", {"written": False, "reason": "no_explicit_change"}))
            return None
        doc = self.build_handoff_doc()
        self.handoff_created_utc = doc["created_utc"]
        path = self.data_dir / UPDATE_HANDOFF_NAME
        if write_fail:
            self._warn_write("injected write failure")
            return None
        tmp = path.with_name(path.name + ".tmp")
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            text = json.dumps(doc, ensure_ascii=True, separators=(",", ":"))
            tmp.write_bytes(text.encode("ascii"))
            os.replace(tmp, path)
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                raise OSError("handoff verify failed")
            self.handoff_doc = dict(doc)
            self.writes.append(UPDATE_HANDOFF_NAME)
            self.events.append(("update_handoff", {"written": True, "mode": doc["mode"], "network": doc["allow_network"]}))
            return dict(doc)
        except OSError as exc:
            self._warn_write(str(exc))
            return None
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def _warn_write(self, detail):
        self.warnings.append(UPDATE_HANDOFF_NAME + ": " + str(detail))
        self.events.append(("update_handoff", {"written": False, "failed": True}))

    # ---- layout model -----------------------------------------------------
    def update_page_layout(self, msgs, *, font_scale=1.0, compact=False):
        """ZH: 按 417×237 设计单位与 DPI 缩放估算更新页矩形；说明用自动换行行数×14，验证不重叠、不越界、单选/复选标题单行完整。 EN: Estimate update-page rectangles in 417×237 design units scaled by DPI; notes use wrapped line count × 14 to verify no overlap/overflow and single-line radio/checkbox captions."""
        scale = max(0.5, float(font_scale))

        def px(value):
            """ZH: 设计单位按 DPI 取整到像素。 EN: Scale a design unit to pixels for DPI."""
            return int(round(float(value) * scale))

        width = px(UPDATE_PAGE_DESIGN_WIDTH)
        height = px(UPDATE_PAGE_DESIGN_HEIGHT)
        safe = px(4)
        cw = width - safe * 2
        check_h = px(17)
        gap = px(2 if compact else 4)
        text_gap = px(4 if compact else 6)
        line_h = px(14)

        def note_h(text):
            """ZH: 自动换行后的说明高度。 EN: Height of a wrapped note."""
            return max(line_h, _wrapped_line_count(text, UPDATE_PAGE_DESIGN_WIDTH - 8, 1.0) * line_h)

        snap = self.page_snapshot()
        change_visible = snap["existing"]
        keep_visible = snap["keep_note_visible"]
        manual_net_visible = snap["manual_net_visible"]
        hint_visible = snap["hint_visible"]
        mode = snap["mode"]
        if mode == "check_startup":
            hint_key = "UpdateModeHintCheckStartup"
        elif mode == "download_ask":
            hint_key = "UpdateModeHintDownloadAsk"
        elif mode == "update_on_exit":
            hint_key = "UpdateModeHintUpdateOnExit" if self.exit_auto_available else "UpdateModeHintDownloadAsk"
        else:
            hint_key = "UpdateModeHintManualOnline" if self.manual_net else "UpdateModeHintManualOffline"
        caption4_key = "UpdateModeUpdateOnExit" if self.exit_auto_available else "UpdateModeUpdateOnExitUnavailable"
        radio_captions = [msgs["UpdateModeManual"], msgs["UpdateModeCheckStartup"], msgs["UpdateModeDownloadAsk"], msgs[caption4_key]]
        caption_lines = {
            "change": _wrapped_line_count(msgs["UpdateChangeCheck"], 389, 1.0),
            "manual_net": _wrapped_line_count(msgs["UpdateManualNetCheck"], 389, 1.0),
            "radio_manual": _wrapped_line_count(radio_captions[0], 389, 1.0),
            "radio_check_startup": _wrapped_line_count(radio_captions[1], 389, 1.0),
            "radio_download_ask": _wrapped_line_count(radio_captions[2], 389, 1.0),
            "radio_update_on_exit": _wrapped_line_count(radio_captions[3], 389, 1.0),
        }
        rects = {}
        y = 0
        if change_visible:
            rects["change"] = {"x": safe, "y": y, "w": cw, "h": check_h}
            y += check_h + gap
            if keep_visible:
                h = note_h(msgs["UpdateKeepNote"])
                rects["keep_note"] = {"x": safe, "y": y, "w": cw, "h": h}
                y += h + text_gap
        scope_h = note_h(msgs["UpdateScopeNote"])
        rects["scope_note"] = {"x": safe, "y": y, "w": cw, "h": scope_h}
        y += scope_h + text_gap
        for idx, key in enumerate(("manual", "check_startup", "download_ask", "update_on_exit")):
            rects["radio_" + key] = {"x": safe, "y": y, "w": cw, "h": check_h}
            y += check_h + (gap if idx < 3 else 0)
        if manual_net_visible:
            y += gap
            rects["manual_net"] = {"x": safe, "y": y, "w": cw, "h": check_h}
            y += check_h
        if hint_visible:
            y += text_gap
            h = note_h(msgs[hint_key])
            rects["hint"] = {"x": safe, "y": y, "w": cw, "h": h}
            y += h
        bottom = height - y
        # ZH: 顺序内联布局不会重叠；显式断言非负高度与最小底部安全边距。 EN: Sequential inline layout cannot overlap; explicitly check non-negative rect heights and minimum bottom safe margin.
        overlaps = False
        ordered = sorted(rects.items(), key=lambda kv: kv[1]["y"])
        for i in range(1, len(ordered)):
            a = ordered[i - 1][1]
            b = ordered[i][1]
            if a["y"] + a["h"] > b["y"]:
                overlaps = True
        return {
            "parent_width": width, "parent_height": height, "left_margin": safe, "right_margin": safe,
            "bottom_margin": bottom, "checkbox_height": check_h, "rects": rects, "note_lines": {
                "scope": _wrapped_line_count(msgs["UpdateScopeNote"], UPDATE_PAGE_DESIGN_WIDTH - 8, 1.0),
                "keep": _wrapped_line_count(msgs["UpdateKeepNote"], UPDATE_PAGE_DESIGN_WIDTH - 8, 1.0) if keep_visible else 0,
                "hint": _wrapped_line_count(msgs[hint_key], UPDATE_PAGE_DESIGN_WIDTH - 8, 1.0) if hint_visible else 0,
            },
            "caption_lines": caption_lines,
            "captions_fit_single_line": all(v == 1 for v in caption_lines.values()),
            "font_scale": scale, "compact_used": bool(compact), "overflow": bool(overlaps or bottom < px(8)),
            "hint_key": hint_key if hint_visible else "",
        }


def _model_utc_text(ts):
    """ZH: 模型用 UTC 秒级 Z 时间戳。 EN: Model UTC second-precision Z timestamp."""
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
