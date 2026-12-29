"""ZH: 记录草稿存储、显式保存发布与最近记录索引服务（纯文件操作，不依赖 Qt）。

记录生命周期：
  开始录制 -> 私有草稿工作区中的独立会话目录（RecordingWriter 继续负责写入）
  结束录制 -> finalize_draft() 校验帧数/文件关闭/索引/完整性/中断标记，得到“待保存/中断/空”草稿
  显式保存 -> save_draft() 校验用户父目录+名称，在目标卷独占临时子目录完整写入并校验后原子发布
  索引失败 -> 文件已保存但最近索引待重试，retry_recent_index() 只补索引、绝不重复复制
  放弃/清理 -> discard_draft() 仅清理自有草稿；cleanup_saved_drafts() 仅回收已保存草稿

EN: Recording draft storage, explicit save/publish and recent-record index service (pure file operations, no Qt).

Lifecycle:
  start -> an isolated session directory in the private draft workspace (RecordingWriter still writes frames)
  stop -> finalize_draft() verifies frame count, closed files, index, integrity and interruption markers
  explicit save -> save_draft() validates the chosen parent+name, writes/verifies in an exclusive staging
    directory on the target volume, then atomically publishes; existing data is never overwritten
  index failure -> the file is saved but the recent index is pending retry; retry_recent_index() never recopies
  discard/cleanup -> discard_draft() only removes owned drafts; cleanup_saved_drafts() reclaims saved drafts

隔离约定：所有可写根目录（草稿工作区与最近索引）都可注入；默认只解析到应用可恢复数据区，且不会在导入、
构造、读取或扫描时创建。首次 begin_draft() 才创建本次会话目录与实例租约。测试必须传入临时目录，绝不操作真实用户记录。
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import secrets
import shutil
import stat
import sys
import threading
import time
import weakref
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from . import protocol as P
from . import recorder as recmod

SCHEMA = "arrayreader.recording_store/1"
INDEX_SCHEMA = "arrayreader.recent_records/1"
DRAFT_PREFIX = "draft_"
STAGE_PREFIX = ".ar_publish_"
STAGE_MARKER = ".arrayreader_staging.json"
PROVENANCE_NAME = "store.json"
CORE_FILES = ("manifest.json", "frames.bin", "index.jsonl", "temps.jsonl")

# Draft states | ZH: 草稿状态
STATE_RECORDING = "recording"      # 采集中 / recording
STATE_ORGANIZING = "organizing"    # 整理中 / finalizing
STATE_READY = "ready"              # 待保存 / pending explicit save
STATE_SAVING = "saving"            # 正在保存 / publishing
STATE_SAVED = "saved"              # 已保存 / published
STATE_INTERRUPTED = "interrupted"  # 中断可恢复待检查 / interrupted, recoverable prefix
STATE_EMPTY = "empty"              # 零帧无可录制内容 / zero-frame draft
STATE_DISCARDED = "discarded"      # 明确放弃 / explicitly discarded
ACTIVE_STATES = (STATE_RECORDING, STATE_ORGANIZING, STATE_SAVING)

# Index sync states | ZH: 索引同步状态
INDEX_SYNCED = "synced"
INDEX_PENDING = "pending"

DRAFT_ID_RE = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$"
INSTANCE_ID_RE = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"

_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}
_ILLEGAL_CHARS = set('<>:"/\\|?*') | {chr(i) for i in range(32)}
_PATH_SEPARATORS = set("/\\")
_STAGING_PATH_OVERHEAD = 64
_MAX_NAME_CHARS = 255


# ---------------------------------------------------------------------------
# Errors | ZH: 异常
# ---------------------------------------------------------------------------
class RecordingStoreError(RuntimeError):
    """ZH: 记录存储服务的基础异常（携带稳定 code）。 EN: Base store error carrying a stable code."""

    def __init__(self, code: str, message: str = ""):
        self.code = code
        self.message = message or code
        super().__init__(f"{code}: {self.message}" if message and message != code else code)


class DraftNotFoundError(RecordingStoreError):
    def __init__(self, draft_id: str, message: str = ""):
        self.draft_id = draft_id
        super().__init__("draft_not_found", message or f"草稿不存在 / Draft not found: {draft_id}")


class IndexReadError(RecordingStoreError):
    pass


class IndexWriteError(RecordingStoreError):
    pass


class StoreSafetyError(RecordingStoreError):
    def __init__(self, message: str = ""):
        super().__init__("unsafe_path", message or "拒绝清理不受本工作区拥有的路径 / Refusing to clean a path not owned by this workspace")


class _PublishError(RecordingStoreError):
    def __init__(self, code: str, message: str = "", status: str = "failed", details: Optional[dict] = None):
        super().__init__(code, message)
        self.status = status
        self.details = details or {}


class _PublishConflict(Exception):
    pass


# ---------------------------------------------------------------------------
# Small helpers | ZH: 小工具
# ---------------------------------------------------------------------------
def _abs_path(value: os.PathLike | str) -> Path:
    return Path(os.path.abspath(os.fspath(value)))


def _now_iso(ts: Optional[float] = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _iso_from_ns(ns: Optional[int]) -> str:
    if not ns:
        return ""
    return _now_iso(ns / 1e9)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _is_junction(path: os.PathLike | str) -> bool:
    fn = getattr(os.path, "isjunction", None)
    if fn is not None:
        try:
            return bool(fn(path))
        except OSError:
            return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    attrs = getattr(st, "st_file_attributes", 0)
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attrs & flag) and stat.S_ISDIR(st.st_mode)


def _is_link_like(path: os.PathLike | str) -> bool:
    try:
        p = Path(path)
        return p.is_symlink() or _is_junction(p)
    except OSError:
        return True


def _is_within(path: Path, root: Path) -> bool:
    "ZH: 解析符号链接/联接后判断 path 是否位于 root 内。 EN: Check path containment after resolving links/junctions."
    try:
        p = os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))
        r = os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(root))))
        return os.path.commonpath([p, r]) == r
    except (OSError, ValueError):
        return False


def _same_path_key(path: os.PathLike | str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(path))))


def _regex_ok(pattern: str, value: str) -> bool:
    import re
    return bool(re.match(pattern, value or ""))


def _file_regular(path: Path) -> bool:
    try:
        return path.is_file() and not _is_link_like(path)
    except OSError:
        return False


def _dir_regular(path: Path) -> bool:
    try:
        return path.is_dir() and not _is_link_like(path)
    except OSError:
        return False


def _pid_alive(pid: Optional[int]) -> bool:
    "ZH: 跨平台进程存活探测（仅用于判断草稿所属实例是否仍运行）。 EN: Cross-platform liveness probe for draft owner instances."
    if pid is None or int(pid) <= 0:
        return False
    pid = int(pid)
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes as wt
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED -> exists
            try:
                code = wt.DWORD()
                if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return int(code.value) == 259  # STILL_ACTIVE
                return True
            finally:
                k32.CloseHandle(h)
        except Exception:
            pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _safe_remove_tree(root: Path, boundary: Path, *, require_prefix: str = "", exact_parent: Optional[Path] = None) -> list[str]:
    """ZH: 仅清理本服务创建的目录：不跟随符号链接/联接，不越界；返回已删除路径。

    EN: Remove only directories created by this service: never follow symlinks/junctions and never leave the boundary.
    """
    root = _abs_path(root)
    boundary = _abs_path(boundary)
    if exact_parent is not None and root.parent != _abs_path(exact_parent):
        raise StoreSafetyError(f"unexpected parent: {root}")
    if require_prefix and not root.name.startswith(require_prefix):
        raise StoreSafetyError(f"unexpected name: {root.name}")
    if _is_link_like(root):
        raise StoreSafetyError(f"refusing link/junction: {root}")
    if not _is_within(root, boundary):
        raise StoreSafetyError(f"outside owned root: {root}")
    if not root.exists():
        return []
    removed: list[str] = []

    def _walk(d: Path) -> None:
        with os.scandir(d) as it:
            entries = list(it)
        for entry in entries:
            p = Path(entry.path)
            try:
                if _is_link_like(p):
                    if _is_junction(p) or entry.is_dir(follow_symlinks=False):
                        os.rmdir(p)
                    else:
                        os.unlink(p)
                    removed.append(str(p))
                elif entry.is_dir(follow_symlinks=False):
                    _walk(p)
                    os.rmdir(p)
                    removed.append(str(p))
                else:
                    os.unlink(p)
                    removed.append(str(p))
            except OSError as exc:
                raise StoreSafetyError(f"failed to remove {p}: {exc}") from exc

    _walk(root)
    try:
        os.rmdir(root)
    except OSError as exc:
        raise StoreSafetyError(f"failed to remove {root}: {exc}") from exc
    removed.append(str(root))
    return removed


def _atomic_write_bytes(path: Path, data: bytes, *, fsync: bool = True) -> None:
    path = Path(path)
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp = parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            if fsync:
                os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _atomic_write_text(path: Path, text: str, *, fsync: bool = True) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"), fsync=fsync)


def _atomic_write_json(path: Path, obj: Any, *, fsync: bool = True) -> str:
    text = json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
    _atomic_write_bytes(path, text.encode("utf-8"), fsync=fsync)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_json_file(path: Path, obj: Any) -> None:
    with open(path, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False, indent=1))
        fh.write("\n")
        fh.flush()


def _read_json_file(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _acquire_lock_file(lock_path: Path, timeout: float = 15.0):
    fh = open(lock_path, "a+b")
    start = time.monotonic()
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0, os.SEEK_END)
                if fh.tell() == 0:
                    fh.write(b"\0")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            if time.monotonic() - start > timeout:
                fh.close()
                raise IndexWriteError("index_lock_timeout", "最近记录索引锁等待超时 / Timed out waiting for recent-index lock")
            time.sleep(0.02)


def _release_lock_file(fh) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    finally:
        try:
            fh.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Default locations (resolved only; never created on import) | ZH: 默认位置
# ---------------------------------------------------------------------------
def default_data_root() -> Path:
    """ZH: 应用可恢复数据区（不是临时目录/安装目录/正式记录目录）；可用 ARRAYREADER_DATA_ROOT 覆盖。

    EN: Application recoverable data area (not temp/install/formal record dirs); override with ARRAYREADER_DATA_ROOT.
    """
    override = os.environ.get("ARRAYREADER_DATA_ROOT")
    if override:
        return _abs_path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return _abs_path(base) / "ArrayReader"
        return _abs_path(Path.home() / "AppData" / "Local" / "ArrayReader")
    if sys.platform == "darwin":
        return _abs_path(Path.home() / "Library" / "Application Support" / "ArrayReader")
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return _abs_path(base) / "ArrayReader"
    return _abs_path(Path.home() / ".local" / "share" / "ArrayReader")


def default_workspace_root() -> Path:
    return default_data_root() / "recording_drafts"


def default_recent_index_path() -> Path:
    return default_data_root() / "recent_records.json"


# ---------------------------------------------------------------------------
# Suggested names | ZH: 建议记录名称
# ---------------------------------------------------------------------------
def _coerce_board(board: Any) -> dict:
    if board is None:
        return {}
    if isinstance(board, Mapping):
        return dict(board)
    out: dict = {}
    for key in ("key", "model", "uid_hex", "source", "alias", "board_id", "rows", "cols",
                "app_version", "hw_revision", "revision", "model_label"):
        if hasattr(board, key):
            val = getattr(board, key)
            if val is not None and not callable(val):
                out[key] = val
    info = getattr(board, "info", None)
    if info is not None:
        for key in ("rows", "cols", "data_len", "model", "hw_revision", "app_version", "uid_hex"):
            if hasattr(info, key):
                out.setdefault(key, getattr(info, key))
    return out


def _coerce_session(session: Any) -> dict:
    if session is None:
        return {}
    if isinstance(session, Mapping):
        return dict(session)
    out: dict = {}
    for key in ("sid", "boot", "mode", "single", "mhz_req", "mhz_ack", "direction",
                "direction_code", "owner_port", "started_wall", "started_utc",
                "profile_id", "profile_rev", "protocol_minor"):
        if hasattr(session, key):
            val = getattr(session, key)
            if val is not None and not callable(val):
                out[key] = val
    return out


def _sanitize_component(value: str, fallback: str = "记录") -> str:
    text = str(value or "").strip()
    out = []
    for ch in text:
        if ch in _ILLEGAL_CHARS or ch in _PATH_SEPARATORS:
            out.append("_")
        else:
            out.append(ch)
    cleaned = "".join(out).strip(" .")
    return cleaned or fallback


def suggest_recording_name(board: Any = None, session: Any = None, *, rows: int = 0, cols: int = 0,
                           when: Optional[float] = None) -> str:
    "ZH: 建议名称包含来源/板型、几何与本地日期时间；模拟数据带“仿真”标记。 EN: Suggested name: source/board, geometry and local timestamp; simulated data is marked."
    b = _coerce_board(board)
    s = _coerce_session(session)
    source = str(b.get("source") or s.get("source") or "")
    is_sim = source.lower() == "sim" or b.get("model") in (0xFF01, 65537) or "sim" in str(b.get("key", "")).lower()
    try:
        r = int(rows or b.get("rows") or 0)
        c = int(cols or b.get("cols") or 0)
    except (TypeError, ValueError):
        r = c = 0
    if is_sim:
        label = "仿真"
    else:
        raw = b.get("board_id") or b.get("model_label") or (f"L{b.get('model')}" if b.get("model") is not None else "")
        label = _sanitize_component(str(raw or ""), "记录")
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(when if when is not None else time.time()))
    parts = [label]
    if r > 0 and c > 0:
        parts.append(f"{r}×{c}")
    parts.append(stamp)
    return "_".join(parts)


# ---------------------------------------------------------------------------
# Data classes | ZH: 数据类
# ---------------------------------------------------------------------------
@dataclass
class StoreHooks:
    """ZH: 可注入文件系统替身（跨卷、磁盘满、只读、进程存活）；默认使用真实文件系统。

    EN: Injectable filesystem stand-ins (cross-volume, disk-full, read-only, process liveness); real FS by default.
    """
    volume_of: Optional[Callable[[Path], str]] = None
    free_bytes: Optional[Callable[[Path], Optional[int]]] = None
    writable: Optional[Callable[[Path], bool]] = None
    copy_file: Optional[Callable[[Path, Path], None]] = None
    pid_alive: Optional[Callable[[int], bool]] = None
    now: Optional[Callable[[], float]] = None


@dataclass
class DraftInfo:
    draft_id: str
    recording_id: str = ""
    directory: str = ""
    instance_id: str = ""
    pid: Optional[int] = None
    state: str = ""
    owner_live: bool = False
    created_utc: str = ""
    started_utc: str = ""
    updated_utc: str = ""
    organized_utc: str = ""
    saved_utc: str = ""
    board: dict = field(default_factory=dict)
    session: dict = field(default_factory=dict)
    source: str = ""
    name_hint: str = ""
    suggested_name: str = ""
    rows: int = 0
    cols: int = 0
    frames: int = 0
    data_bytes: int = 0
    duration_s: float = 0.0
    temps: int = 0
    saved_path: str = ""
    index_state: str = ""
    index_error: str = ""
    last_error: str = ""
    incomplete: bool = False
    recoverable_prefix: bool = False
    recoverable_frames: int = 0
    draft_cleaned: bool = False
    recovered_from: str = ""
    recovered_to: str = ""
    last_publish: dict = field(default_factory=dict)
    verification: dict = field(default_factory=dict)
    created_ns: int = 0
    started_ns: int = 0
    updated_ns: int = 0
    label: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, owner_live: Optional[bool] = None, directory: Optional[str] = None) -> "DraftInfo":
        allowed = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in dict(data).items() if k in allowed}
        kwargs.pop("owner_live", None)
        if owner_live is not None:
            kwargs["owner_live"] = owner_live
        if directory is not None:
            kwargs["directory"] = directory
        kwargs.setdefault("draft_id", "")
        return cls(**kwargs)

    def public_dict(self) -> dict:
        d = self.to_dict()
        return d


@dataclass
class VerificationReport:
    draft_id: str = ""
    state: str = ""
    ok: bool = False
    complete: bool = False
    incomplete: bool = False
    interrupted: bool = False
    recoverable_prefix: bool = False
    recoverable_frames: int = 0
    frames: int = 0
    indexed_frames: int = 0
    prefix_frames: int = 0
    frames_bytes: int = 0
    indexed_bytes: int = 0
    trailing_bytes: int = 0
    index_rows: int = 0
    bad_index_lines: int = 0
    temp_events: int = 0
    duration_s: float = 0.0
    rows: int = 0
    cols: int = 0
    empty_content: bool = False
    owner_live: bool = False
    manifest_present: bool = False
    manifest_ok: bool = False
    manifest_complete: bool = False
    index_ok: bool = False
    frames_ok: bool = False
    crc_ok: bool = False
    counts_ok: bool = False
    temps_ok: bool = False
    context_ok: bool = False
    files_closed: bool = False
    writer_checked: bool = False
    writer_closed: Optional[bool] = None
    writer_thread_ended: Optional[bool] = None
    writer_files_closed: Optional[bool] = None
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    checks: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FinalizeResult:
    ok: bool
    state: str = ""
    code: str = ""
    message: str = ""
    draft_id: str = ""
    draft: Optional[DraftInfo] = None
    verification: Optional[VerificationReport] = None
    checks: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    recoverable_prefix: bool = False
    recovered_prefix: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


@dataclass
class SaveResult:
    ok: bool
    status: str = ""
    code: str = ""
    message: str = ""
    draft_id: str = ""
    recording_id: str = ""
    target_path: str = ""
    mode: str = ""
    frames: int = 0
    incomplete: bool = False
    bytes_copied: int = 0
    index_status: str = ""
    index_error: str = ""
    index_pending: bool = False
    conflict: bool = False
    suggested_name: str = ""
    retryable: bool = True
    draft_cleaned: bool = False
    details: dict = field(default_factory=dict)

    @property
    def saved(self) -> bool:
        return bool(self.ok and self.target_path and self.status in ("saved", "saved_index_pending"))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["saved"] = self.saved
        return d


@dataclass
class TargetValidation:
    ok: bool
    code: str = ""
    message: str = ""
    parent: str = ""
    name: str = ""
    target: str = ""
    suggested_name: str = ""
    status: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class OpenResult:
    ok: bool
    code: str = ""
    message: str = ""
    path: str = ""
    added_to_recent: bool = False
    index_status: str = ""
    index_error: str = ""
    index_pending: bool = False
    summary: dict = field(default_factory=dict)
    read_only: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class HistoryCandidate:
    path: str
    name: str = ""
    valid: bool = False
    schema: str = ""
    status: str = ""
    incomplete: bool = False
    frames: int = 0
    rows: int = 0
    cols: int = 0
    duration_s: float = 0.0
    size_bytes: int = 0
    source: str = ""
    board: dict = field(default_factory=dict)
    session: dict = field(default_factory=dict)
    created_utc: str = ""
    ended_utc: str = ""
    error_code: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class HistoryScan:
    root: str
    candidates: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    generated_utc: str = ""

    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "generated_utc": self.generated_utc,
            "candidates": [c.to_dict() if isinstance(c, HistoryCandidate) else c for c in self.candidates],
            "errors": list(self.errors),
        }


@dataclass
class IndexSnapshot:
    path: str
    exists: bool = False
    etag: str = ""
    revision: int = 0
    updated_utc: str = ""
    entries: list = field(default_factory=list)
    corrupt: bool = False
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class IndexWriteResult:
    ok: bool
    code: str = ""
    message: str = ""
    etag: str = ""
    revision: int = 0
    entries: list = field(default_factory=list)
    current_etag: str = ""
    snapshot: Optional[IndexSnapshot] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


@dataclass
class ImportResult:
    ok: bool
    code: str = ""
    message: str = ""
    imported: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    entries: list = field(default_factory=list)
    etag: str = ""
    index_status: str = ""
    index_error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DiscardPreview:
    draft_id: str
    directory: str = ""
    owned: bool = False
    owner_live: bool = False
    state: str = ""
    board: dict = field(default_factory=dict)
    session: dict = field(default_factory=dict)
    label: str = ""
    started_utc: str = ""
    duration_s: float = 0.0
    frames: int = 0
    data_bytes: int = 0
    irreversible: bool = True
    can_discard: bool = False
    code: str = ""
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DiscardResult:
    ok: bool
    code: str = ""
    message: str = ""
    draft_id: str = ""
    removed: bool = False
    removed_files: list = field(default_factory=list)
    preview: Optional[DiscardPreview] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RecoveryResult:
    ok: bool
    code: str = ""
    message: str = ""
    draft_id: str = ""
    recovered_draft_id: str = ""
    original: Optional[DraftInfo] = None
    recovered: Optional[DraftInfo] = None
    frames: int = 0
    prefix_frames: int = 0
    trailing_bytes: int = 0
    original_preserved: bool = False
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RecoverResult:
    ok: bool
    recovered: list = field(default_factory=list)
    reconciled: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "recovered": [r.to_dict() if isinstance(r, RecoveryResult) else r for r in self.recovered],
            "reconciled": list(self.reconciled),
            "skipped": list(self.skipped),
            "errors": list(self.errors),
            "message": self.message,
        }


@dataclass
class CleanupResult:
    ok: bool
    removed_drafts: list = field(default_factory=list)
    removed_meta: list = field(default_factory=list)
    kept_meta_pending: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    freed_bytes: int = 0
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RetryResult:
    ok: bool
    code: str = ""
    message: str = ""
    synced: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    results: list = field(default_factory=list)
    index_error: str = ""
    etag: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RecordSummary:
    path: str = ""
    name: str = ""
    valid: bool = False
    error_code: str = ""
    error: str = ""
    schema: str = ""
    status: str = ""
    incomplete: bool = False
    frames: int = 0
    rows: int = 0
    cols: int = 0
    duration_s: float = 0.0
    temps: int = 0
    size_bytes: int = 0
    source: str = ""
    board: dict = field(default_factory=dict)
    session: dict = field(default_factory=dict)
    created_utc: str = ""
    ended_utc: str = ""
    end_reason: str = ""
    recording_id: str = ""
    draft_id: str = ""
    provenance_path: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _PrefixScan:
    directory: Path
    manifest: Optional[dict] = None
    manifest_present: bool = False
    manifest_ok: bool = False
    manifest_error: str = ""
    files_present: dict = field(default_factory=dict)
    link_files: list = field(default_factory=list)
    frames_present: bool = False
    frames_size: int = 0
    rows: list = field(default_factory=list)  # validated indexed prefix rows
    raw_index_lines: list = field(default_factory=list)
    candidate_rows: int = 0
    index_present: bool = False
    index_all_valid: bool = True
    index_all_newlines: bool = True
    index_trailing_partial: bool = False
    index_bad_lines: int = 0
    index_contiguous: bool = True
    index_error: str = ""
    prefix_end: int = 0
    frame_errors: list = field(default_factory=list)
    temps_present: bool = False
    temps_lines: list = field(default_factory=list)
    temps_count: int = 0
    temps_bad_lines: int = 0
    temps_trailing_partial: bool = False
    temps_error: str = ""
    info: dict = field(default_factory=dict)
    rows_n: int = 0
    cols_n: int = 0
    data_len: int = 0
    duration_s: float = 0.0


# ---------------------------------------------------------------------------
# Directory analysis | ZH: 目录分析（只读）
# ---------------------------------------------------------------------------
def _pick_info(manifest: Mapping[str, Any]) -> dict:
    infos = manifest.get("info_by_role") or {}
    if isinstance(infos, Mapping):
        for key in ("1", 1):
            if str(key) in infos and isinstance(infos[str(key)], Mapping):
                return dict(infos[str(key)])
        for val in infos.values():
            if isinstance(val, Mapping):
                return dict(val)
    return {}


def _scan_prefix_files(directory: os.PathLike | str, *, verify_crc: bool = True) -> _PrefixScan:
    d = _abs_path(directory)
    scan = _PrefixScan(directory=d)
    for name in CORE_FILES:
        p = d / name
        regular = _file_regular(p)
        scan.files_present[name] = regular
        if not regular and _is_link_like(p):
            scan.link_files.append(str(p))

    manifest_path = d / "manifest.json"
    scan.manifest_present = bool(scan.files_present.get("manifest.json"))
    if scan.manifest_present:
        try:
            obj = _read_json_file(manifest_path)
            if isinstance(obj, dict):
                scan.manifest = obj
            else:
                scan.manifest_error = "manifest_not_object"
        except Exception as exc:
            scan.manifest_error = f"manifest_unreadable: {exc}"
    else:
        scan.manifest_error = "manifest_missing"
    manifest = scan.manifest or {}
    scan.info = _pick_info(manifest)
    try:
        scan.rows_n = int(scan.info.get("rows", 0) or 0)
        scan.cols_n = int(scan.info.get("cols", 0) or 0)
        scan.data_len = int(scan.info.get("data_len", 0) or 0)
    except (TypeError, ValueError):
        scan.rows_n = scan.cols_n = scan.data_len = 0
    schema_ok = manifest.get("schema") == recmod.SCHEMA if isinstance(manifest, dict) and manifest else False
    scan.manifest_ok = bool(scan.manifest is not None and schema_ok)
    if scan.manifest is not None and not schema_ok:
        scan.manifest_error = scan.manifest_error or f"schema_mismatch: {manifest.get('schema')!r}"

    frames_path = d / "frames.bin"
    scan.frames_present = bool(scan.files_present.get("frames.bin"))
    if scan.files_present.get("frames.bin"):
        try:
            scan.frames_size = frames_path.stat().st_size
        except OSError as exc:
            scan.frame_errors.append(f"frames_stat_failed: {exc}")
            scan.frames_size = 0

    # --- index.jsonl | ZH: 索引（宽容解析完整前缀） ---
    index_path = d / "index.jsonl"
    scan.index_present = bool(scan.files_present.get("index.jsonl"))
    candidates: list[tuple[dict, bytes]] = []
    if scan.index_present:
        try:
            raw = index_path.read_bytes()
        except OSError as exc:
            raw = b""
            scan.index_error = f"index_unreadable: {exc}"
            scan.index_all_valid = False
        expected_end = 0
        pos = 0
        if raw:
            for line in raw.splitlines(keepends=True):
                is_last = (pos + len(line) == len(raw))
                pos += len(line)
                had_nl = line.endswith(b"\n")
                stripped = line.strip()
                if not stripped:
                    scan.index_all_valid = False
                    scan.index_bad_lines += 1
                    scan.index_error = scan.index_error or "blank_index_line"
                    break
                try:
                    obj = json.loads(line.decode("utf-8"))
                except Exception:
                    if is_last and not had_nl:
                        scan.index_trailing_partial = True
                        scan.index_all_valid = False
                    else:
                        scan.index_bad_lines += 1
                        scan.index_all_valid = False
                        scan.index_error = scan.index_error or "bad_index_json"
                    break
                okrow = (
                    isinstance(obj, dict)
                    and isinstance(obj.get("offset"), int)
                    and isinstance(obj.get("len"), int)
                    and isinstance(obj.get("i"), int)
                    and isinstance(obj.get("recv_mono_ns"), int)
                )
                if not okrow:
                    scan.index_all_valid = False
                    scan.index_bad_lines += 1
                    scan.index_error = scan.index_error or "bad_index_row"
                    break
                if not had_nl:
                    scan.index_all_newlines = False
                if obj["offset"] != expected_end or obj["len"] <= 0:
                    scan.index_all_valid = False
                    scan.index_contiguous = False
                    scan.index_bad_lines += 1
                    scan.index_error = scan.index_error or "index_offset_mismatch"
                    break
                candidates.append((obj, line))
                expected_end += obj["len"]
        scan.candidate_rows = len(candidates)
        # validate frames for candidate rows, building the recoverable prefix
        if scan.files_present.get("frames.bin") and candidates:
            try:
                with open(frames_path, "rb") as fh:
                    prefix_end = 0
                    for obj, line in candidates:
                        if obj["offset"] != prefix_end:
                            scan.frame_errors.append("frame_offset_mismatch")
                            break
                        end = prefix_end + obj["len"]
                        if end > scan.frames_size:
                            scan.frame_errors.append("frame_outside_frames_bin")
                            break
                        fh.seek(obj["offset"])
                        blob = fh.read(obj["len"])
                        if len(blob) != obj["len"]:
                            scan.frame_errors.append("short_frame_read")
                            break
                        if verify_crc:
                            try:
                                fr = P.unpack_frame(blob)
                                if fr.kind != P.DATA:
                                    raise ValueError(f"unexpected frame kind {fr.kind}")
                                if scan.data_len and len(fr.payload) != scan.data_len:
                                    raise ValueError("frame payload length mismatch")
                            except Exception as exc:
                                scan.frame_errors.append(f"frame_invalid: {exc}")
                                break
                        scan.rows.append(obj)
                        scan.raw_index_lines.append(line.decode("utf-8", errors="replace"))
                        prefix_end = end
                    scan.prefix_end = prefix_end
            except OSError as exc:
                scan.frame_errors.append(f"frames_unreadable: {exc}")
        if scan.rows:
            try:
                scan.duration_s = max(0.0, (int(scan.rows[-1].get("recv_mono_ns", 0)) - int(scan.rows[0].get("recv_mono_ns", 0))) / 1e9)
            except (TypeError, ValueError):
                scan.duration_s = 0.0
    else:
        scan.index_all_valid = False
        scan.index_error = scan.index_error or "index_missing"

    # --- temps.jsonl | ZH: 温度事件（宽容尾行） ---
    temps_path = d / "temps.jsonl"
    scan.temps_present = bool(scan.files_present.get("temps.jsonl"))
    if scan.temps_present:
        try:
            raw = temps_path.read_bytes()
        except OSError as exc:
            raw = b""
            scan.temps_error = f"temps_unreadable: {exc}"
        pos = 0
        for line in raw.splitlines(keepends=True):
            is_last = (pos + len(line) == len(raw))
            pos += len(line)
            if not line.strip():
                continue
            try:
                json.loads(line.decode("utf-8"))
                scan.temps_lines.append(line.decode("utf-8"))
                scan.temps_count += 1
            except Exception:
                if is_last and not line.endswith(b"\n"):
                    scan.temps_trailing_partial = True
                else:
                    scan.temps_bad_lines += 1
                    scan.temps_error = scan.temps_error or "bad_temps_json"
                break
    return scan


def _analyse_directory(directory: os.PathLike | str, *, verify_crc: bool = True) -> VerificationReport:
    d = _abs_path(directory)
    scan = _scan_prefix_files(d, verify_crc=verify_crc)
    manifest = scan.manifest or {}
    counts = manifest.get("counts") if isinstance(manifest, dict) else {}
    counts = counts if isinstance(counts, Mapping) else {}
    recovery = manifest.get("recovery") if isinstance(manifest, dict) else {}
    recovery = recovery if isinstance(recovery, Mapping) else {}
    integrity = manifest.get("integrity") if isinstance(manifest, dict) else {}
    integrity = integrity if isinstance(integrity, Mapping) else {}

    report = VerificationReport()
    report.manifest_present = bool(scan.manifest_present)
    report.manifest_ok = scan.manifest_ok
    report.frames = len(scan.rows)
    report.indexed_frames = len(scan.rows)
    report.prefix_frames = len(scan.rows)
    report.frames_bytes = scan.frames_size
    report.indexed_bytes = scan.prefix_end
    report.trailing_bytes = max(0, scan.frames_size - scan.prefix_end) if scan.files_present.get("frames.bin") else scan.frames_size
    report.index_rows = scan.candidate_rows
    report.bad_index_lines = scan.index_bad_lines + (1 if scan.index_trailing_partial else 0)
    report.temp_events = scan.temps_count
    report.duration_s = scan.duration_s
    report.rows = scan.rows_n
    report.cols = scan.cols_n
    report.empty_content = bool(
        len(scan.rows) == 0 and scan.candidate_rows == 0 and scan.frames_size == 0 and scan.temps_count == 0
    )

    files_ok = all(scan.files_present.get(n) for n in CORE_FILES) and not scan.link_files
    report.checks["files_present"] = files_ok
    if scan.link_files:
        report.errors.append("symlink_or_junction_in_record")
    if not scan.manifest_ok:
        report.errors.append(scan.manifest_error or "manifest_invalid")
    if not scan.index_present:
        report.errors.append("index_missing")
    if not scan.frames_present:
        report.errors.append("frames_missing")
    if not scan.temps_present:
        report.errors.append("temps_missing")
    if scan.index_trailing_partial:
        report.errors.append("trailing_partial_index_line")
    if scan.index_bad_lines:
        report.errors.append("bad_index_lines")
    report.errors.extend(scan.frame_errors)

    prefix_ok = len(scan.rows) > 0
    report.recoverable_prefix = prefix_ok
    report.recoverable_frames = len(scan.rows) if prefix_ok else 0

    report.index_ok = bool(
        scan.index_present
        and scan.index_all_valid
        and scan.index_all_newlines
        and not scan.index_trailing_partial
        and scan.index_bad_lines == 0
        and scan.index_contiguous
        and scan.candidate_rows == len(scan.rows)
        and scan.prefix_end == scan.frames_size
        and not scan.frame_errors
    )
    report.frames_ok = bool(
        scan.files_present.get("frames.bin")
        and not scan.frame_errors
        and scan.prefix_end == scan.frames_size
    )
    report.crc_ok = bool(report.frames_ok and not scan.frame_errors)

    # manifest counts must match actual indexed prefix / temps | ZH: 清单计数必须与实际一致
    def _cnt(key: str, default: Any = None) -> Any:
        return counts.get(key, default)

    counts_ok = bool(
        report.manifest_ok
        and _cnt("frames") == len(scan.rows)
        and _cnt("data_frames", _cnt("frames")) == len(scan.rows)
        and _cnt("index_rows") == len(scan.rows)
        and _cnt("index_lines", _cnt("index_rows")) == len(scan.rows)
        and _cnt("temp_events", 0) == scan.temps_count
    )
    report.temps_ok = bool(scan.temps_present and scan.temps_bad_lines == 0 and not scan.temps_trailing_partial)
    report.counts_ok = counts_ok
    if not counts_ok and report.manifest_ok:
        report.errors.append("manifest_counts_mismatch")
    if not report.temps_ok:
        report.errors.append(scan.temps_error or "temps_invalid")

    # context | ZH: 上下文（板卡/会话/标定等原始快照）
    context_errors: list[str] = []
    if report.manifest_ok:
        for key in ("board", "session", "info_by_role", "calibration", "files", "time_base"):
            if key not in manifest:
                context_errors.append(f"context_missing_{key}")
        if not isinstance(manifest.get("board"), Mapping) or not manifest.get("board"):
            context_errors.append("context_board_invalid")
        if not isinstance(manifest.get("session"), Mapping):
            context_errors.append("context_session_invalid")
        if not isinstance(manifest.get("info_by_role"), Mapping) or not manifest.get("info_by_role"):
            context_errors.append("context_info_missing")
        if "components" not in manifest:
            report.warnings.append("components_snapshot_missing")
    else:
        context_errors.append("manifest_unavailable")
    report.context_ok = not context_errors
    if context_errors:
        report.warnings.extend(context_errors)

    writer_error = manifest.get("writer_error") if isinstance(manifest, dict) else None
    manifest_complete = bool(
        report.manifest_ok
        and manifest.get("status") == "complete"
        and recovery.get("in_progress") is False
        and bool(manifest.get("ended_utc"))
        and isinstance(integrity, Mapping)
        and integrity.get("ok") is True
        and integrity.get("index_matches") is True
        and not writer_error
    )
    report.manifest_complete = manifest_complete
    if writer_error:
        report.errors.append(f"writer_error: {writer_error}")
    if not report.manifest_ok:
        pass
    elif not manifest_complete:
        if manifest.get("status") != "complete":
            report.errors.append(f"manifest_status_{manifest.get('status')}")
        if recovery.get("in_progress") is not False:
            report.errors.append("manifest_recovery_in_progress")
        if not manifest.get("ended_utc"):
            report.errors.append("manifest_not_ended")
        if not (isinstance(integrity, Mapping) and integrity.get("ok") is True and integrity.get("index_matches") is True):
            report.errors.append("manifest_integrity_not_ok")

    report.complete = bool(
        report.manifest_ok
        and manifest_complete
        and files_ok
        and report.index_ok
        and report.frames_ok
        and report.crc_ok
        and report.counts_ok
        and report.temps_ok
    )
    report.files_closed = manifest_complete
    report.incomplete = not report.complete
    report.interrupted = not manifest_complete
    report.ok = report.complete
    report.checks.update({
        "manifest_present": report.manifest_present,
        "manifest_ok": report.manifest_ok,
        "manifest_complete": manifest_complete,
        "context_ok": report.context_ok,
        "files_present": files_ok,
        "index_ok": report.index_ok,
        "frames_ok": report.frames_ok,
        "crc_ok": report.crc_ok,
        "counts_ok": report.counts_ok,
        "temps_ok": report.temps_ok,
        "files_closed": report.files_closed,
        "recoverable_prefix": report.recoverable_prefix,
        "complete": report.complete,
        "empty_content": report.empty_content,
    })
    return report


# ---------------------------------------------------------------------------
# Record inspection (read-only) | ZH: 现有记录只读检查
# ---------------------------------------------------------------------------
def _inspect_record_dir(path: os.PathLike | str) -> RecordSummary:
    p = _abs_path(path)
    s = RecordSummary(path=str(p), name=p.name)
    try:
        if not p.exists():
            s.error_code = "record_not_found"
            s.error = "记录目录不存在 / Record directory not found"
            return s
        if not p.is_dir():
            s.error_code = "not_a_directory"
            s.error = "不是记录目录 / Not a directory"
            return s
        mp = p / "manifest.json"
        if not _file_regular(mp):
            s.error_code = "missing_manifest"
            s.error = "缺少 manifest.json / manifest.json missing"
            return s
        try:
            manifest = _read_json_file(mp)
        except Exception as exc:
            s.error_code = "manifest_unreadable"
            s.error = f"清单不可读 / manifest unreadable: {exc}"
            return s
        if not isinstance(manifest, dict):
            s.error_code = "manifest_unreadable"
            s.error = "清单格式错误 / manifest is not an object"
            return s
        s.schema = str(manifest.get("schema") or "")
        s.status = str(manifest.get("status") or "")
        s.created_utc = str(manifest.get("created_utc") or "")
        s.ended_utc = str(manifest.get("ended_utc") or "")
        s.end_reason = str(manifest.get("end_reason") or "")
        board = manifest.get("board") if isinstance(manifest.get("board"), Mapping) else {}
        session = manifest.get("session") if isinstance(manifest.get("session"), Mapping) else {}
        s.board = dict(board)
        s.session = dict(session)
        s.source = str(board.get("source") or ("sim" if str(board.get("board_id") or "") == "SIM" else ""))
        info = _pick_info(manifest)
        try:
            s.rows = int(info.get("rows", 0) or 0)
            s.cols = int(info.get("cols", 0) or 0)
        except (TypeError, ValueError):
            s.rows = s.cols = 0
        if s.schema != recmod.SCHEMA:
            s.error_code = "schema_mismatch"
            s.error = f"记录格式不兼容 / schema mismatch: {s.schema!r}"
            return s
        for req in ("frames.bin", "index.jsonl", "temps.jsonl"):
            if not _file_regular(p / req):
                s.error_code = "missing_record_file"
                s.error = f"缺少 {req} / missing {req}"
                return s
        try:
            raw_index = (p / "index.jsonl").read_text(encoding="utf-8")
        except Exception as exc:
            s.error_code = "index_unreadable"
            s.error = f"索引不可读 / index unreadable: {exc}"
            return s
        rows: list[dict] = []
        for line in raw_index.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                break
        s.frames = len(rows)
        if rows:
            try:
                s.duration_s = max(0.0, (int(rows[-1].get("recv_mono_ns", 0)) - int(rows[0].get("recv_mono_ns", 0))) / 1e9)
            except (TypeError, ValueError):
                s.duration_s = 0.0
        try:
            tpath = p / "temps.jsonl"
            s.temps = sum(1 for line in tpath.read_text(encoding="utf-8").splitlines() if line.strip())
        except Exception:
            s.temps = 0
        total = 0
        try:
            with os.scandir(p) as it:
                for entry in it:
                    if entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
        except OSError:
            total = 0
        s.size_bytes = total
        # provenance (optional, read-only) | ZH: 可选保存来源
        prov = p / PROVENANCE_NAME
        if _file_regular(prov):
            s.provenance_path = str(prov)
            try:
                pd = _read_json_file(prov)
                if isinstance(pd, dict):
                    s.recording_id = str(pd.get("recording_id") or "")
                    s.draft_id = str(pd.get("draft_id") or "")
                    if bool(pd.get("incomplete")):
                        s.incomplete = True
            except Exception:
                pass
        if s.status != "complete":
            s.incomplete = True
        if s.frames <= 0:
            s.error_code = "empty_record"
            s.error = "记录没有帧 / Recording has no frames"
            return s
        if s.rows <= 0:
            s.error_code = "empty_matrix"
            s.error = "记录没有有效矩阵 / Recording has no matrix geometry"
            return s
        s.valid = True
        return s
    except OSError as exc:
        s.error_code = "record_unreadable"
        s.error = f"记录不可读 / record unreadable: {exc}"
        return s


def _provenance_matches(target: os.PathLike | str, recording_id: str) -> bool:
    if not recording_id:
        return False
    p = _abs_path(target)
    prov = p / PROVENANCE_NAME
    if not _file_regular(prov) or not _file_regular(p / "manifest.json"):
        return False
    try:
        data = _read_json_file(prov)
    except Exception:
        return False
    return isinstance(data, dict) and data.get("schema") == SCHEMA and str(data.get("recording_id") or "") == recording_id


# ---------------------------------------------------------------------------
# Store | ZH: 存储服务
# ---------------------------------------------------------------------------
_ACTIVE_LOCK = threading.RLock()
_ACTIVE_STORES: "weakref.WeakValueDictionary[str, RecordingStore]" = weakref.WeakValueDictionary()


class RecordingStore:
    """ZH: 草稿工作区与最近索引服务。所有写路径必须使用注入的私有根或显式用户父目录。

    EN: Draft workspace and recent-index service. Every write path uses the injected private root or an explicit user parent.
    """

    def __init__(self, workspace_root: os.PathLike | str | None = None,
                 recent_index_path: os.PathLike | str | None = None, *,
                 instance_id: Optional[str] = None, pid: Optional[int] = None,
                 hooks: Optional[StoreHooks] = None, max_path_chars: int = 240,
                 space_margin_bytes: int = 8 * 1024 * 1024,
                 max_recent_entries: int = 200):
        self.workspace_root = _abs_path(workspace_root) if workspace_root is not None else default_workspace_root()
        if recent_index_path is None:
            self.recent_index_path = self.workspace_root.parent / "recent_records.json"
        else:
            self.recent_index_path = _abs_path(recent_index_path)
        self.hooks = hooks or StoreHooks()
        self.pid = int(pid) if pid is not None else os.getpid()
        self.instance_id = instance_id or f"inst_{self.pid}_{secrets.token_hex(4)}"
        if not _regex_ok(INSTANCE_ID_RE, self.instance_id):
            raise ValueError(f"invalid instance_id: {self.instance_id!r}")
        self.max_path_chars = int(max_path_chars)
        self.space_margin_bytes = int(space_margin_bytes)
        self.max_recent_entries = int(max_recent_entries)
        self._lock = threading.RLock()
        self._writers: dict[str, Any] = {}
        self._saving: set[str] = set()
        self._closed = False
        self._instance_token = secrets.token_hex(3)
        self._started_ns = self._now_ns()
        with _ACTIVE_LOCK:
            existing = _ACTIVE_STORES.get(self.instance_id)
            if existing is not None and existing is not self:
                raise RecordingStoreError("instance_id_in_use", f"实例 ID 已被占用 / Instance id already active: {self.instance_id}")
            _ACTIVE_STORES[self.instance_id] = self
        self._lease_ready = False

    # ------------------------------------------------------------------ paths
    @property
    def drafts_dir(self) -> Path:
        return self.workspace_root / "drafts"

    @property
    def meta_dir(self) -> Path:
        return self.workspace_root / "meta"

    @property
    def instances_dir(self) -> Path:
        return self.workspace_root / "instances"

    @property
    def pending_index_dir(self) -> Path:
        return self.workspace_root / "pending_index"

    def draft_dir(self, draft_id: str) -> Path:
        return self.drafts_dir / draft_id

    def _ensure_workspace(self) -> None:
        for p in (self.workspace_root, self.drafts_dir, self.meta_dir, self.instances_dir):
            if p.exists():
                if not p.is_dir():
                    raise RecordingStoreError("workspace_invalid", f"工作区路径不是目录 / Workspace path is not a directory: {p}")
                if _is_link_like(p):
                    raise StoreSafetyError(f"工作区目录不能是链接/联接 / Workspace directory must not be a link or junction: {p}")
            else:
                p.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ time
    def _now(self) -> float:
        if self.hooks.now is not None:
            return float(self.hooks.now())
        return time.time()

    def _now_ns(self) -> int:
        if self.hooks.now is not None:
            return int(float(self.hooks.now()) * 1e9)
        return time.time_ns()

    # ------------------------------------------------------------------ instance lease
    def _lease_path(self) -> Path:
        return self.instances_dir / f"{self.instance_id}.json"

    def _write_lease(self, state: str) -> None:
        self._ensure_workspace()
        doc = {
            "schema": SCHEMA,
            "instance_id": self.instance_id,
            "pid": self.pid,
            "state": state,
            "started_utc": _iso_from_ns(self._started_ns),
            "updated_utc": _now_iso(self._now()),
            "app": "ArrayReader",
        }
        _atomic_write_json(self._lease_path(), doc, fsync=False)
        self._lease_ready = True

    def _read_lease(self, instance_id: str) -> Optional[dict]:
        p = self.instances_dir / f"{instance_id}.json"
        try:
            data = _read_json_file(p)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _instance_is_live(self, instance_id: str, pid: Optional[int]) -> bool:
        if not instance_id:
            return False
        lease = self._read_lease(instance_id)
        if isinstance(lease, dict) and lease.get("state") == "closed":
            return False
        lease_pid = lease.get("pid") if isinstance(lease, dict) else None
        effective_pid = pid if pid is not None else lease_pid
        if effective_pid == os.getpid():
            with _ACTIVE_LOCK:
                return _ACTIVE_STORES.get(instance_id) is not None
        if effective_pid is None:
            return False
        if self.hooks.pid_alive is not None:
            try:
                return bool(self.hooks.pid_alive(int(effective_pid)))
            except Exception:
                return False
        return _pid_alive(int(effective_pid))

    def _owner_live(self, meta: Mapping[str, Any]) -> bool:
        return self._instance_is_live(str(meta.get("instance_id") or ""), meta.get("pid"))

    def _can_operate(self, meta: Mapping[str, Any]) -> tuple[bool, str, str]:
        if meta.get("instance_id") == self.instance_id:
            return True, "", ""
        if self._owner_live(meta):
            return False, "instance_alive", "草稿属于另一个仍在运行的实例，不能代替它保存/放弃 / Draft belongs to another running instance"
        return True, "", ""

    def close(self) -> None:
        "ZH: 结束本实例租约（不结束、不删除、不保存任何草稿）。 EN: End this instance lease without finalizing, saving or deleting any draft."
        if self._closed:
            return
        self._closed = True
        with _ACTIVE_LOCK:
            if _ACTIVE_STORES.get(self.instance_id) is self:
                try:
                    del _ACTIVE_STORES[self.instance_id]
                except KeyError:
                    pass
        try:
            if self._lease_ready:
                self._write_lease("closed")
        except Exception:
            pass
        with self._lock:
            self._writers.clear()

    def __enter__(self) -> "RecordingStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ meta
    def _meta_path(self, draft_id: str) -> Path:
        return self.meta_dir / f"{draft_id}.json"

    def _validate_draft_id(self, draft_id: str) -> str:
        did = str(draft_id or "")
        if not _regex_ok(DRAFT_ID_RE, did) or ".." in did:
            raise DraftNotFoundError(did, f"非法草稿 ID / Invalid draft id: {draft_id!r}")
        return did

    def _load_meta(self, draft_id: str) -> dict:
        did = self._validate_draft_id(draft_id)
        p = self._meta_path(did)
        if not p.exists():
            raise DraftNotFoundError(did)
        try:
            data = _read_json_file(p)
        except Exception as exc:
            raise RecordingStoreError("draft_metadata_corrupt", f"草稿元数据损坏 / Draft metadata corrupt: {did}: {exc}") from exc
        if not isinstance(data, dict) or data.get("draft_id") != did or data.get("schema") != SCHEMA:
            raise RecordingStoreError("draft_metadata_corrupt", f"草稿元数据无效 / Invalid draft metadata: {did}")
        return data

    def _meta_info(self, meta: Mapping[str, Any]) -> DraftInfo:
        did = str(meta.get("draft_id") or "")
        info = DraftInfo.from_dict(meta, owner_live=self._owner_live(meta), directory=str(self.draft_dir(did)))
        return info

    def _write_meta(self, meta: dict) -> None:
        self._ensure_workspace()
        meta["schema"] = SCHEMA
        meta["updated_ns"] = self._now_ns()
        meta["updated_utc"] = _iso_from_ns(meta["updated_ns"])
        _atomic_write_json(self._meta_path(str(meta["draft_id"])), meta)

    def _try_resolve_draft(self, draft_ref: Any) -> Optional[dict]:
        "ZH: 接受 draft_id、DraftInfo 或 draft 目录；不是草稿则返回 None（供另存为区分正式记录）。"
        if isinstance(draft_ref, DraftInfo):
            candidate = draft_ref.draft_id
        else:
            text = os.fspath(draft_ref) if isinstance(draft_ref, (str, os.PathLike)) else ""
            if not text:
                return None
            p = _abs_path(text)
            if p.exists() and p.is_dir():
                if not (_is_within(p, self.drafts_dir) and p.parent == self.drafts_dir):
                    if not _regex_ok(DRAFT_ID_RE, str(text)):
                        return None
                candidate = p.name
            else:
                # allow a plain id, or a path to a (possibly missing) draft dir inside the workspace
                if (os.sep in text or "/" in text or "\\" in text) and not _is_within(p, self.drafts_dir):
                    return None
                candidate = p.name if (os.sep in text or "/" in text or "\\" in text) else text
        if not _regex_ok(DRAFT_ID_RE, candidate) or ".." in candidate:
            return None
        try:
            return self._load_meta(candidate)
        except DraftNotFoundError:
            return None
        except RecordingStoreError:
            return None

    def load_draft(self, draft_ref: Any) -> DraftInfo:
        meta = self._try_resolve_draft(draft_ref)
        if meta is None:
            did = draft_ref.draft_id if isinstance(draft_ref, DraftInfo) else str(draft_ref)
            raise DraftNotFoundError(did)
        return self._meta_info(meta)

    def list_drafts(self, **kwargs) -> list[DraftInfo]:
        return self.scan_drafts(**kwargs)

    # ------------------------------------------------------------------ begin draft
    def _new_draft_id(self, now: float) -> str:
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
        return f"{DRAFT_PREFIX}{stamp}_{self._instance_token}_{secrets.token_hex(4)}"

    def begin_draft(self, *, board: Any = None, session: Any = None, name_hint: str = "",
                    draft_id: Optional[str] = None, rows: int = 0, cols: int = 0) -> DraftInfo:
        """ZH: 为一次录制会话原子创建独立私有草稿目录与所有权元数据（空目录，可直接传给 RecordingWriter）。

        EN: Atomically claim an isolated private draft directory and ownership metadata for one recording session
        (the directory is empty and can be passed directly to RecordingWriter).
        """
        if self._closed:
            raise RecordingStoreError("store_closed", "存储服务已关闭 / Store is closed")
        b = _coerce_board(board)
        s = _coerce_session(session)
        source = str(b.get("source") or s.get("source") or "")
        try:
            r = int(rows or b.get("rows") or 0)
            c = int(cols or b.get("cols") or 0)
        except (TypeError, ValueError):
            r = c = 0
        now = self._now()
        now_ns = int(now * 1e9)
        self._ensure_workspace()
        if not self._lease_ready:
            self._write_lease("open")
        chosen_id = ""
        chosen_dir: Optional[Path] = None
        if draft_id is not None:
            chosen_id = self._validate_draft_id(draft_id)
            ddir = self.draft_dir(chosen_id)
            try:
                os.mkdir(ddir)
            except FileExistsError as exc:
                raise RecordingStoreError("draft_exists", f"草稿目录已存在 / Draft directory exists: {ddir}") from exc
            chosen_dir = ddir
        else:
            for _ in range(64):
                cand = self._new_draft_id(now)
                ddir = self.draft_dir(cand)
                try:
                    os.mkdir(ddir)
                    chosen_id, chosen_dir = cand, ddir
                    break
                except FileExistsError:
                    continue
            if chosen_dir is None:
                raise RecordingStoreError("draft_id_exhausted", "无法分配唯一草稿目录 / Could not allocate a unique draft directory")
        suggested = (name_hint or "").strip() or suggest_recording_name(b, s, rows=r, cols=c, when=now)
        meta = {
            "schema": SCHEMA,
            "draft_id": chosen_id,
            "recording_id": secrets.token_hex(8),
            "instance_id": self.instance_id,
            "pid": self.pid,
            "state": STATE_RECORDING,
            "owner_live": True,
            "created_utc": _iso_from_ns(now_ns),
            "created_ns": now_ns,
            "started_utc": _iso_from_ns(now_ns),
            "started_ns": now_ns,
            "updated_utc": _iso_from_ns(now_ns),
            "updated_ns": now_ns,
            "organized_utc": "",
            "saved_utc": "",
            "board": b,
            "session": s,
            "source": source,
            "name_hint": (name_hint or "").strip(),
            "suggested_name": suggested,
            "rows": r,
            "cols": c,
            "frames": 0,
            "data_bytes": 0,
            "duration_s": 0.0,
            "temps": 0,
            "saved_path": "",
            "index_state": "",
            "index_error": "",
            "last_error": "",
            "incomplete": False,
            "recoverable_prefix": False,
            "recoverable_frames": 0,
            "draft_cleaned": False,
            "recovered_from": "",
            "recovered_to": "",
            "last_publish": {},
            "verification": {},
            "label": f"{'仿真' if source == 'sim' else (b.get('board_id') or b.get('key') or '记录')} · {b.get('uid_hex', '')}".strip(" ·"),
        }
        try:
            self._write_meta(meta)
        except Exception:
            try:
                os.rmdir(chosen_dir)
            except OSError:
                pass
            raise
        return self._meta_info(meta)

    # ------------------------------------------------------------------ writer binding
    def bind_writer(self, draft_ref: Any, writer: Any) -> DraftInfo:
        "ZH: 绑定本次录制使用的 RecordingWriter，整理/校验时用于确认写线程结束与文件已关闭。 EN: Bind the RecordingWriter so finalize/verify can confirm the writer thread ended and files closed."
        info = self.load_draft(draft_ref)
        with self._lock:
            self._writers[info.draft_id] = writer
        return info

    def _bound_writer(self, draft_id: str, writer: Any = None) -> Any:
        if writer is not None:
            return writer
        with self._lock:
            return self._writers.get(draft_id)

    @staticmethod
    def _writer_state(writer: Any) -> dict:
        closed = bool(getattr(writer, "closed", False))
        thread = getattr(writer, "_thread", None)
        if thread is not None:
            try:
                thread_ended = not bool(thread.is_alive())
            except Exception:
                thread_ended = False
        else:
            thread_ended = bool(closed)
        handles = []
        for name in ("_frames", "_index", "_temps"):
            h = getattr(writer, name, None)
            if h is not None:
                handles.append(bool(getattr(h, "closed", False)))
        files_closed = all(handles) if handles else bool(closed)
        stopped = bool(closed and thread_ended and files_closed)
        return {"closed": closed, "thread_ended": thread_ended, "files_closed": files_closed,
                "stopped": stopped, "error": getattr(writer, "error", None),
                "overflow": bool(getattr(writer, "overflow", False))}

    # ------------------------------------------------------------------ verification
    def _evaluate_draft(self, meta: Mapping[str, Any], *, writer: Any = None,
                        writer_stopped: Optional[bool] = None,
                        verify_crc: bool = True, abnormal: bool = False) -> VerificationReport:
        did = str(meta.get("draft_id") or "")
        ddir = self.draft_dir(did)
        report = _analyse_directory(ddir, verify_crc=verify_crc)
        report.draft_id = did
        meta_state = str(meta.get("state") or STATE_RECORDING)
        owner_live = self._owner_live(meta)
        report.owner_live = owner_live
        w = writer if writer is not None else self._bound_writer(did)
        w_state: Optional[dict] = None
        if w is not None:
            w_state = self._writer_state(w)
            report.writer_checked = True
            report.writer_closed = w_state["closed"]
            report.writer_thread_ended = w_state["thread_ended"]
            report.writer_files_closed = w_state["files_closed"]
            report.files_closed = bool(report.files_closed and w_state["closed"] and w_state["thread_ended"] and w_state["files_closed"])
            if w_state.get("error"):
                report.errors.append(f"writer_error: {w_state['error']}")
            if w_state.get("overflow"):
                report.errors.append("writer_overflow")
            if writer_stopped is None:
                writer_stopped = w_state["stopped"]
        elif writer_stopped is None:
            if meta_state in ACTIVE_STATES:
                # Without a bound writer we can only infer completion from a complete manifest for a live owner.
                writer_stopped = True if (not owner_live or report.complete) else False
            else:
                writer_stopped = True
        if w_state is None and meta_state in ACTIVE_STATES and owner_live and report.complete and writer_stopped:
            report.warnings.append("writer_unverified_inferred_from_manifest")

        state = meta_state
        if meta_state in ACTIVE_STATES:
            if meta_state == STATE_SAVING and owner_live:
                state = STATE_SAVING
            elif not writer_stopped:
                state = meta_state
            else:
                if report.empty_content:
                    state = STATE_EMPTY
                elif abnormal:
                    state = STATE_INTERRUPTED
                elif report.complete:
                    state = STATE_READY
                else:
                    state = STATE_INTERRUPTED
        elif meta_state == STATE_READY:
            if report.empty_content:
                state = STATE_EMPTY
            elif abnormal:
                state = STATE_INTERRUPTED
            elif report.complete and not bool(meta.get("incomplete")):
                state = STATE_READY
            else:
                state = STATE_INTERRUPTED
        elif meta_state == STATE_INTERRUPTED:
            state = STATE_INTERRUPTED
            if report.empty_content:
                state = STATE_EMPTY
        elif meta_state == STATE_EMPTY:
            state = STATE_EMPTY
        elif meta_state == STATE_SAVED:
            state = STATE_SAVED
        elif meta_state == STATE_DISCARDED:
            state = STATE_DISCARDED
        if abnormal and state == STATE_READY:
            state = STATE_INTERRUPTED
        if state in (STATE_INTERRUPTED, STATE_READY) and report.empty_content:
            state = STATE_EMPTY

        report.state = state
        report.incomplete = bool(
            state != STATE_READY and state != STATE_SAVED
            or not report.complete
            or bool(meta.get("incomplete"))
        )
        report.interrupted = state == STATE_INTERRUPTED
        report.ok = bool(state == STATE_READY and report.complete and not report.incomplete and not abnormal)
        if state == STATE_SAVED:
            report.incomplete = bool(meta.get("incomplete")) or not report.complete
            report.ok = bool(report.complete)
        report.recoverable_prefix = bool(report.prefix_frames > 0)
        report.recoverable_frames = report.prefix_frames if report.recoverable_prefix else 0
        report.checks.update({
            "files_closed": report.files_closed,
            "writer_checked": report.writer_checked,
            "writer_closed": report.writer_closed,
            "writer_thread_ended": report.writer_thread_ended,
            "writer_files_closed": report.writer_files_closed,
            "state": state,
            "incomplete": report.incomplete,
            "interrupted": report.interrupted,
            "ok": report.ok,
            "recoverable_prefix": report.recoverable_prefix,
            "recoverable_frames": report.recoverable_frames,
        })
        return report

    def verify_draft(self, draft_ref: Any, *, writer: Any = None, verify_crc: bool = True) -> VerificationReport:
        "ZH: 只读校验草稿（不改变状态/文件）；返回帧数、索引、完整性、写线程/文件关闭、中断与可恢复前缀。 EN: Read-only draft verification."
        meta = self._try_resolve_draft(draft_ref)
        if meta is None:
            did = draft_ref.draft_id if isinstance(draft_ref, DraftInfo) else str(draft_ref)
            raise DraftNotFoundError(did)
        return self._evaluate_draft(meta, writer=writer, verify_crc=verify_crc)

    # ------------------------------------------------------------------ finalize
    def finalize_draft(self, draft_ref: Any, *, writer: Any = None, reason: str = "",
                       abnormal: bool = False, verify_crc: bool = True) -> FinalizeResult:
        """ZH: 结束写入后的整理校验：验证写线程/文件关闭、帧数、索引、完整性、中断标记；返回待保存/中断/空状态。

        调用前必须已调用 RecordingWriter.close()；若仍有写线程或句柄未结束则返回 writer_active，不修改草稿。
        EN: Post-write organization check: verifies writer thread/closed files, frame count, index, integrity and
        interruption markers; returns ready/interrupted/empty. RecordingWriter.close() must already have been called;
        an active writer returns writer_active without changing the draft.
        """
        meta = self._try_resolve_draft(draft_ref)
        if meta is None:
            did = draft_ref.draft_id if isinstance(draft_ref, DraftInfo) else str(draft_ref)
            return FinalizeResult(ok=False, state="", code="draft_not_found", message=f"草稿不存在 / Draft not found: {did}", draft_id=str(did))
        did = str(meta["draft_id"])
        allowed, code, msg = self._can_operate(meta)
        if not allowed:
            return FinalizeResult(ok=False, state=str(meta.get("state") or ""), code=code, message=msg, draft_id=did)
        prev_state = str(meta.get("state") or STATE_RECORDING)
        if prev_state == STATE_DISCARDED:
            return FinalizeResult(ok=False, state=prev_state, code="draft_not_found", message="草稿已放弃 / Draft was discarded", draft_id=did)
        if prev_state == STATE_SAVED:
            return FinalizeResult(ok=False, state=prev_state, code="already_saved", message="草稿已保存 / Draft already saved", draft_id=did)
        if prev_state == STATE_SAVING and self._owner_live(meta):
            return FinalizeResult(ok=False, state=prev_state, code="draft_busy", message="正在保存，不能整理 / Draft is being saved", draft_id=did)
        w = self._bound_writer(did, writer)
        if prev_state in ACTIVE_STATES:
            if w is not None:
                ws = self._writer_state(w)
                if not ws["stopped"]:
                    return FinalizeResult(ok=False, state=prev_state, code="writer_active",
                                          message="录制写线程/文件尚未结束，请先 close() / Writer thread or files still active; close it first",
                                          draft_id=did)
            elif self._owner_live(meta) and prev_state != STATE_ORGANIZING:
                probe = _analyse_directory(self.draft_dir(did), verify_crc=verify_crc)
                if not probe.complete:
                    return FinalizeResult(ok=False, state=prev_state, code="writer_active",
                                          message="未绑定写入器且清单未完成，无法确认录制已停止 / Writer not bound and manifest incomplete",
                                          draft_id=did, verification=probe)
            # mark organizing before heavy verification | ZH: 整理中
            meta["state"] = STATE_ORGANIZING
            try:
                self._write_meta(meta)
            except Exception as exc:
                return FinalizeResult(ok=False, state=prev_state, code="metadata_write_failed",
                                      message=f"无法写入草稿元数据 / Cannot write draft metadata: {exc}", draft_id=did)
        report = self._evaluate_draft(meta, writer=w, writer_stopped=True if prev_state in ACTIVE_STATES else None,
                                      verify_crc=verify_crc, abnormal=abnormal)
        if report.state in ACTIVE_STATES:
            # restore previous active state if evaluation could not finish | ZH: 恢复原状态
            meta["state"] = prev_state
            try:
                self._write_meta(meta)
            except Exception:
                pass
            return FinalizeResult(ok=False, state=prev_state, code="writer_active",
                                  message="录制写入尚未结束，无法完成整理 / Recording writer is still active",
                                  draft_id=did, verification=report)
        now_ns = self._now_ns()
        meta.update({
            "state": report.state,
            "frames": report.prefix_frames,
            "data_bytes": report.indexed_bytes if report.prefix_frames else report.frames_bytes,
            "duration_s": report.duration_s,
            "temps": report.temp_events,
            "incomplete": report.incomplete,
            "recoverable_prefix": report.recoverable_prefix,
            "recoverable_frames": report.recoverable_frames,
            "organized_utc": _iso_from_ns(now_ns),
            "updated_ns": now_ns,
            "updated_utc": _iso_from_ns(now_ns),
            "last_error": "",
            "verification": {
                "ok": report.ok, "complete": report.complete, "state": report.state,
                "frames": report.prefix_frames, "index_ok": report.index_ok,
                "frames_ok": report.frames_ok, "crc_ok": report.crc_ok, "counts_ok": report.counts_ok,
                "temps_ok": report.temps_ok, "context_ok": report.context_ok,
                "files_closed": report.files_closed, "writer_checked": report.writer_checked,
                "writer_closed": report.writer_closed, "writer_thread_ended": report.writer_thread_ended,
                "writer_files_closed": report.writer_files_closed,
                "recoverable_prefix": report.recoverable_prefix,
                "recoverable_frames": report.recoverable_frames,
                "errors": list(report.errors[-12:]),
                "warnings": list(report.warnings[-12:]),
            },
        })
        if not meta.get("name_hint"):
            rows = report.rows or int(meta.get("rows") or 0)
            cols = report.cols or int(meta.get("cols") or 0)
            if rows and cols:
                meta["rows"], meta["cols"] = rows, cols
                meta["suggested_name"] = suggest_recording_name(meta.get("board"), meta.get("session"), rows=rows, cols=cols, when=self._now())
        if report.state == STATE_INTERRUPTED:
            meta["last_error"] = reason or "; ".join(report.errors[:3]) or "interrupted"
        try:
            self._write_meta(meta)
        except Exception as exc:
            return FinalizeResult(ok=False, state=report.state, code="metadata_write_failed",
                                  message=f"无法写入草稿元数据 / Cannot write draft metadata: {exc}", draft_id=did,
                                  verification=report)
        with self._lock:
            if w is not None and self._writer_state(w)["stopped"]:
                self._writers.pop(did, None)
        code, message = "", ""
        if report.state == STATE_EMPTY:
            code, message = "zero_frames", "未收到可录制的数据 / No frames captured"
        elif report.state == STATE_INTERRUPTED:
            code, message = "interrupted", "录制中断，待检查 / Recording interrupted; inspect or recover the valid prefix"
        return FinalizeResult(
            ok=bool(report.ok), state=report.state, code=code, message=message, draft_id=did,
            draft=self._meta_info(meta), verification=report, checks=dict(report.checks),
            errors=list(report.errors), warnings=list(report.warnings),
            recoverable_prefix=bool(report.recoverable_prefix), recovered_prefix=bool(report.recoverable_prefix),
        )

    def mark_interrupted(self, draft_ref: Any, *, reason: str = "", writer: Any = None) -> FinalizeResult:
        "ZH: 断线/异常收尾：强制标记“中断，待检查”（不能用普通保存冒充完整记录）。 EN: Mark abnormal stops as interrupted (never silently complete)."
        return self.finalize_draft(draft_ref, writer=writer, reason=reason, abnormal=True)

    # ------------------------------------------------------------------ scan / recovery
    def scan_drafts(self, *, include_saved: bool = False, include_empty: bool = True,
                    reconcile: bool = False) -> list[DraftInfo]:
        """ZH: 扫描自有草稿工作区（不扫描用户目录），区分仍在运行的实例与崩溃草稿；默认只读。

        EN: Scan the owned draft workspace only (never user directories); distinguishes running instances from
        crashed drafts. Read-only by default; reconcile=True persists dead-owner transitions.
        """
        out: list[DraftInfo] = []
        if not self.meta_dir.exists():
            return out
        try:
            entries = sorted(self.meta_dir.glob("*.json"), key=lambda p: p.name)
        except OSError:
            return out
        for mp in entries:
            did = mp.stem
            if not _regex_ok(DRAFT_ID_RE, did) or ".." in did:
                continue
            try:
                meta = self._load_meta(did)
            except Exception as exc:
                out.append(DraftInfo(draft_id=did, directory=str(self.draft_dir(did)), state="corrupt",
                                     owner_live=False, last_error=str(exc)))
                continue
            info = self._meta_info(meta)
            prev_state = str(meta.get("state") or STATE_RECORDING)
            if prev_state == STATE_DISCARDED:
                continue
            if prev_state == STATE_SAVED:
                if include_saved:
                    out.append(info)
                continue
            if prev_state in (STATE_RECORDING, STATE_ORGANIZING, STATE_SAVING) and not info.owner_live:
                # owner died: saving with published target dedupes to saved; otherwise inspect prefix read-only
                if prev_state == STATE_SAVING:
                    target = str((meta.get("last_publish") or {}).get("target") or "")
                    rec_id = str((meta.get("last_publish") or {}).get("recording_id") or meta.get("recording_id") or "")
                    if target and _provenance_matches(target, rec_id):
                        info.state = STATE_SAVED
                        info.saved_path = target
                        info.incomplete = bool((meta.get("last_publish") or {}).get("incomplete"))
                        info.index_state = INDEX_PENDING
                        info.label = info.label or _abs_path(target).name
                        info.owner_live = False
                        info.verification = dict(info.verification or {}, reconciled=True)
                        if reconcile:
                            self._reconcile_saved_meta(meta)
                        if include_saved:
                            out.append(info)
                        continue
                rep = _analyse_directory(self.draft_dir(did), verify_crc=True)
                info.owner_live = False
                if rep.empty_content:
                    eff = STATE_EMPTY
                elif rep.complete:
                    eff = STATE_READY
                else:
                    eff = STATE_INTERRUPTED
                info.state = eff
                info.frames = rep.prefix_frames
                info.data_bytes = rep.indexed_bytes
                info.duration_s = rep.duration_s
                info.temps = rep.temp_events
                info.recoverable_prefix = rep.recoverable_prefix
                info.recoverable_frames = rep.recoverable_frames
                info.incomplete = eff != STATE_READY
                if meta.get("recovered_to"):
                    info.recovered_to = str(meta.get("recovered_to"))
                if reconcile:
                    meta.update({
                        "state": eff, "frames": rep.prefix_frames, "data_bytes": rep.indexed_bytes,
                        "duration_s": rep.duration_s, "temps": rep.temp_events,
                        "recoverable_prefix": rep.recoverable_prefix,
                        "recoverable_frames": rep.recoverable_frames,
                        "incomplete": eff != STATE_READY,
                        "last_error": meta.get("last_error") or "owner_instance_not_running",
                    })
                    if prev_state == STATE_SAVING:
                        lp = dict(meta.get("last_publish") or {})
                        lp.update({"state": "aborted_before_publish", "error": "owner_instance_crashed"})
                        meta["last_publish"] = lp
                        if eff == STATE_READY:
                            meta["last_error"] = ""
                    try:
                        self._write_meta(meta)
                    except Exception:
                        pass
                if eff == STATE_EMPTY and not include_empty:
                    continue
                out.append(info)
                continue
            if prev_state in ACTIVE_STATES and info.owner_live:
                # another (or this) instance is still running: never treat as crash
                info.incomplete = True
                out.append(info)
                continue
            if prev_state == STATE_EMPTY:
                if include_empty:
                    out.append(info)
                continue
            if prev_state == STATE_INTERRUPTED and not info.recoverable_frames:
                info.recoverable_prefix = bool(meta.get("recoverable_prefix"))
                info.recoverable_frames = int(meta.get("recoverable_frames") or 0)
            out.append(info)
        out.sort(key=lambda d: (int(d.started_ns or d.created_ns or 0), d.draft_id), reverse=True)
        return out

    def _reconcile_dead_active_meta(self, meta: dict, info: DraftInfo) -> None:
        "ZH: 将已死实例在保存/整理中断的草稿元数据收敛到可重试状态（不复制、不删除数据）。 EN: Move a dead instance's interrupted save/finalize metadata to a retryable state without copying or deleting data."
        now_ns = self._now_ns()
        prev = str(meta.get("state") or "")
        meta.update({
            "state": info.state,
            "frames": info.frames,
            "data_bytes": info.data_bytes,
            "duration_s": info.duration_s,
            "temps": info.temps,
            "incomplete": info.state != STATE_READY,
            "recoverable_prefix": info.recoverable_prefix,
            "recoverable_frames": info.recoverable_frames,
            "updated_ns": now_ns,
            "updated_utc": _iso_from_ns(now_ns),
        })
        if prev == STATE_SAVING:
            lp = dict(meta.get("last_publish") or {})
            lp.update({"state": "aborted_before_publish", "error": "owner_instance_crashed"})
            meta["last_publish"] = lp
        if info.state == STATE_READY:
            meta["last_error"] = ""
        else:
            meta["last_error"] = meta.get("last_error") or "owner_instance_not_running"
        try:
            self._write_meta(meta)
        except Exception:
            pass

    def _reconcile_saved_meta(self, meta: dict, *, index_error: str = "") -> None:
        now_ns = self._now_ns()
        lp = dict(meta.get("last_publish") or {})
        target = str(lp.get("target") or meta.get("saved_path") or "")
        lp.update({"state": "published", "target": target, "published_utc": lp.get("published_utc") or _iso_from_ns(now_ns)})
        meta.update({
            "state": STATE_SAVED,
            "saved_path": target,
            "saved_utc": meta.get("saved_utc") or _iso_from_ns(now_ns),
            "last_publish": lp,
            "index_state": meta.get("index_state") or INDEX_PENDING,
            "index_error": index_error or meta.get("index_error") or "",
            "updated_ns": now_ns,
            "updated_utc": _iso_from_ns(now_ns),
        })
        try:
            self._write_meta(meta)
        except Exception:
            pass

    def recover_draft(self, draft_ref: Any, *, verify_crc: bool = True) -> RecoveryResult:
        """ZH: 从自有草稿恢复已校验的完整帧前缀，生成标记为不完整的新草稿；原始草稿文件保持不变。

        EN: Recover the verified complete prefix from an owned draft into a new draft explicitly marked incomplete;
        the original draft files are preserved untouched.
        """
        meta = self._try_resolve_draft(draft_ref)
        if meta is None:
            did = draft_ref.draft_id if isinstance(draft_ref, DraftInfo) else str(draft_ref)
            return RecoveryResult(ok=False, code="draft_not_found", message=f"草稿不存在 / Draft not found: {did}", draft_id=str(did))
        did = str(meta["draft_id"])
        allowed, code, msg = self._can_operate(meta)
        if not allowed:
            return RecoveryResult(ok=False, code=code, message=msg, draft_id=did)
        prev_state = str(meta.get("state") or STATE_RECORDING)
        if prev_state == STATE_DISCARDED:
            return RecoveryResult(ok=False, code="draft_not_found", message="草稿已放弃 / Draft discarded", draft_id=did)
        if prev_state == STATE_SAVED:
            return RecoveryResult(ok=False, code="already_saved", message="草稿已保存 / Draft already saved", draft_id=did)
        if meta.get("recovered_to"):
            existing = None
            try:
                existing = self.load_draft(meta["recovered_to"])
            except Exception:
                existing = None
            if existing is not None:
                return RecoveryResult(ok=True, code="already_recovered", message="已恢复过 / Already recovered",
                                      draft_id=did, recovered_draft_id=existing.draft_id, original=self._meta_info(meta),
                                      recovered=existing, frames=existing.frames, prefix_frames=existing.frames,
                                      original_preserved=True)
        w = self._bound_writer(did)
        if prev_state in ACTIVE_STATES and self._owner_live(meta):
            if w is not None and not self._writer_state(w)["stopped"]:
                return RecoveryResult(ok=False, code="recording_active", message="仍在录制，不能恢复 / Recording still active", draft_id=did)
            if w is None and prev_state != STATE_ORGANIZING:
                probe = _analyse_directory(self.draft_dir(did), verify_crc=verify_crc)
                if not probe.complete:
                    return RecoveryResult(ok=False, code="instance_alive", message="草稿仍属于运行中的实例 / Draft still belongs to a running instance", draft_id=did)
        report = self._evaluate_draft(meta, writer=w, verify_crc=verify_crc)
        if report.state == STATE_READY and report.ok and not meta.get("incomplete"):
            return RecoveryResult(ok=True, code="already_ready", message="草稿已通过完整性校验，无需恢复 / Draft is already complete and ready",
                                  draft_id=did, original=self._meta_info(meta), frames=report.prefix_frames,
                                  prefix_frames=report.prefix_frames, original_preserved=True)
        if report.prefix_frames <= 0:
            return RecoveryResult(ok=False, code="no_recoverable_frames", message="没有可恢复的完整帧，原草稿保留 / No complete frames to recover; original draft preserved",
                                  draft_id=did, original=self._meta_info(meta), frames=0, prefix_frames=0,
                                  trailing_bytes=report.trailing_bytes, original_preserved=True,
                                  details={"errors": list(report.errors)})
        # prescan to materialize normalized files | ZH: 预扫描以生成规范化恢复副本
        scan = _scan_prefix_files(self.draft_dir(did), verify_crc=verify_crc)
        if not scan.manifest_ok or not scan.manifest:
            return RecoveryResult(ok=False, code="manifest_unreadable", message="清单不可读，无法生成可回放恢复副本 / Manifest unreadable; cannot build replayable recovery",
                                  draft_id=did, original=self._meta_info(meta), prefix_frames=len(scan.rows),
                                  trailing_bytes=report.trailing_bytes, original_preserved=True)
        if not scan.rows:
            return RecoveryResult(ok=False, code="no_recoverable_frames", message="没有可恢复的完整帧 / No complete frames to recover",
                                  draft_id=did, original=self._meta_info(meta), prefix_frames=0,
                                  trailing_bytes=report.trailing_bytes, original_preserved=True)
        self._ensure_workspace()
        now = self._now()
        now_ns = int(now * 1e9)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
        new_id = ""
        new_dir: Optional[Path] = None
        for _ in range(64):
            cand = f"draft_rec_{stamp}_{self._instance_token}_{secrets.token_hex(4)}"
            cand_dir = self.draft_dir(cand)
            try:
                os.mkdir(cand_dir)
                new_id, new_dir = cand, cand_dir
                break
            except FileExistsError:
                continue
        if new_dir is None:
            return RecoveryResult(ok=False, code="draft_id_exhausted", message="无法分配恢复草稿目录 / Could not allocate recovery draft", draft_id=did)
        new_recording_id = secrets.token_hex(8)
        try:
            self._materialize_incomplete(new_dir, self.draft_dir(did), scan, draft_id=new_id,
                                         recording_id=new_recording_id, recovered_from=did, now=now)
            new_rep = _analyse_directory(new_dir, verify_crc=True)
            if not (new_rep.manifest_ok and new_rep.index_ok and new_rep.frames_ok and new_rep.crc_ok
                    and new_rep.counts_ok and new_rep.temps_ok and new_rep.prefix_frames == len(scan.rows)):
                raise RecordingStoreError("recovery_verify_failed", "恢复副本校验失败 / Recovered copy failed verification: " + "; ".join(new_rep.errors[:4]))
        except Exception as exc:
            try:
                _safe_remove_tree(new_dir, self.drafts_dir, require_prefix=DRAFT_PREFIX, exact_parent=self.drafts_dir)
            except Exception:
                pass
            return RecoveryResult(ok=False, code="recovery_write_failed", message=f"写出恢复副本失败 / Failed to write recovered copy: {exc}", draft_id=did,
                                  trailing_bytes=report.trailing_bytes, original_preserved=True)
        n_frames = len(scan.rows)
        new_meta = {
            "schema": SCHEMA,
            "draft_id": new_id,
            "recording_id": new_recording_id,
            "instance_id": self.instance_id,
            "pid": self.pid,
            "state": STATE_INTERRUPTED,
            "owner_live": True,
            "created_utc": _iso_from_ns(now_ns),
            "created_ns": now_ns,
            "started_utc": meta.get("started_utc") or _iso_from_ns(now_ns),
            "started_ns": meta.get("started_ns") or now_ns,
            "updated_utc": _iso_from_ns(now_ns),
            "updated_ns": now_ns,
            "organized_utc": _iso_from_ns(now_ns),
            "saved_utc": "",
            "board": dict(meta.get("board") or {}),
            "session": dict(meta.get("session") or {}),
            "source": meta.get("source") or "",
            "name_hint": meta.get("name_hint") or "",
            "suggested_name": meta.get("suggested_name") or suggest_recording_name(meta.get("board"), meta.get("session"), rows=scan.rows_n, cols=scan.cols_n, when=now),
            "rows": scan.rows_n or int(meta.get("rows") or 0),
            "cols": scan.cols_n or int(meta.get("cols") or 0),
            "frames": n_frames,
            "data_bytes": scan.prefix_end,
            "duration_s": scan.duration_s,
            "temps": scan.temps_count,
            "saved_path": "",
            "index_state": "",
            "index_error": "",
            "last_error": "recovered_interrupted_prefix",
            "incomplete": True,
            "recoverable_prefix": True,
            "recoverable_frames": n_frames,
            "draft_cleaned": False,
            "recovered_from": did,
            "recovered_to": "",
            "last_publish": {},
            "verification": {
                "ok": False, "complete": False, "state": STATE_INTERRUPTED,
                "frames": n_frames, "recoverable_prefix": True, "recoverable_frames": n_frames,
                "trailing_bytes_dropped": max(0, scan.frames_size - scan.prefix_end),
                "recovered_from": did,
            },
            "label": meta.get("label") or "",
        }
        try:
            self._write_meta(new_meta)
        except Exception as exc:
            try:
                _safe_remove_tree(new_dir, self.drafts_dir, require_prefix=DRAFT_PREFIX, exact_parent=self.drafts_dir)
            except Exception:
                pass
            return RecoveryResult(ok=False, code="recovery_metadata_failed", message=f"写出恢复草稿元数据失败 / Failed to write recovered metadata: {exc}",
                                  draft_id=did, original_preserved=True)
        # Mark original metadata; original files untouched | ZH: 仅更新原草稿元数据，原始文件不变
        orig_now = self._now_ns()
        meta.update({
            "state": STATE_INTERRUPTED if prev_state in ACTIVE_STATES else prev_state,
            "incomplete": True,
            "recoverable_prefix": True,
            "recoverable_frames": n_frames,
            "recovered_to": new_id,
            "updated_ns": orig_now,
            "updated_utc": _iso_from_ns(orig_now),
            "verification": dict(meta.get("verification") or {}, recovered_to=new_id, recovered_frames=n_frames),
        })
        try:
            self._write_meta(meta)
        except Exception:
            pass
        with self._lock:
            if w is not None and self._writer_state(w)["stopped"]:
                self._writers.pop(did, None)
        try:
            recovered_info = self.load_draft(new_id)
        except Exception:
            recovered_info = DraftInfo.from_dict(new_meta, owner_live=True, directory=str(self.draft_dir(new_id)))
        return RecoveryResult(
            ok=True, code="recovered", message="已恢复完整帧前缀并标记为不完整；原始草稿保留 / Recovered verified prefix, marked incomplete; original preserved",
            draft_id=did, recovered_draft_id=new_id, original=self._meta_info(meta), recovered=recovered_info,
            frames=n_frames, prefix_frames=n_frames, trailing_bytes=max(0, scan.frames_size - scan.prefix_end),
            original_preserved=True,
            details={"dropped_tail_bytes": max(0, scan.frames_size - scan.prefix_end), "bad_index_lines": scan.index_bad_lines,
                     "index_trailing_partial": scan.index_trailing_partial, "temps_trailing_partial": scan.temps_trailing_partial},
        )

    def recover_crashed_drafts(self, *, verify_crc: bool = True) -> RecoverResult:
        "ZH: 恢复扫描：只处理已死亡的自有实例草稿；发布后崩溃按录制 ID 去重，不新建副本、不触碰运行中实例。 EN: Crash recovery scan: only dead owned instances; dedupes post-publish crashes by recording id; never touches running instances."
        result = RecoverResult(ok=True)
        infos = self.scan_drafts(include_saved=True, include_empty=True, reconcile=False)
        for info in infos:
            meta = None
            try:
                meta = self._load_meta(info.draft_id)
            except Exception as exc:
                result.errors.append(f"{info.draft_id}: {exc}")
                continue
            prev_state = str(meta.get("state") or "")
            # dedupe: published target exists for a saving draft
            if prev_state == STATE_SAVING and not info.owner_live:
                lp = meta.get("last_publish") or {}
                target = str(lp.get("target") or "")
                rec_id = str(lp.get("recording_id") or meta.get("recording_id") or "")
                if target and _provenance_matches(target, rec_id):
                    self._reconcile_saved_meta(meta)
                    entry_ok, err = self._add_saved_target_index(meta, target)
                    meta["index_state"] = INDEX_SYNCED if entry_ok else INDEX_PENDING
                    meta["index_error"] = "" if entry_ok else err
                    try:
                        self._write_meta(meta)
                    except Exception:
                        pass
                    result.reconciled.append({"draft_id": info.draft_id, "target": target,
                                              "recording_id": rec_id, "deduped": True,
                                              "index_status": meta["index_state"], "index_error": meta.get("index_error", "")})
                    continue
            if info.owner_live and prev_state in ACTIVE_STATES:
                # Running instance: not a crash | ZH: 仍在运行的实例不是崩溃
                result.skipped.append({"draft_id": info.draft_id, "code": "instance_alive", "state": prev_state})
                continue
            if prev_state in ACTIVE_STATES and not info.owner_live and info.state in (STATE_READY, STATE_EMPTY):
                # Crashed during finalize or before publish: files are complete/empty and the draft is retryable.
                self._reconcile_dead_active_meta(meta, info)
                result.reconciled.append({"draft_id": info.draft_id, "state": info.state,
                                          "reconciled": True, "deduped": False,
                                          "reason": "crashed_before_publish" if prev_state == STATE_SAVING else "crashed_during_organize"})
                continue
            if prev_state in (STATE_SAVED, STATE_DISCARDED, STATE_EMPTY):
                continue
            if info.state in (STATE_READY, STATE_SAVED):
                continue
            if meta.get("recovered_to"):
                result.skipped.append({"draft_id": info.draft_id, "code": "already_recovered", "recovered_to": meta.get("recovered_to")})
                continue
            if info.state == STATE_INTERRUPTED and not info.recoverable_frames and prev_state == STATE_INTERRUPTED:
                # already finalized as interrupted; still attempt recovery if complete prefix exists
                probe = self.recover_draft(info.draft_id, verify_crc=verify_crc)
                if probe.ok:
                    result.recovered.append(probe)
                else:
                    result.skipped.append({"draft_id": info.draft_id, "code": probe.code, "message": probe.message})
                continue
            rr = self.recover_draft(info.draft_id, verify_crc=verify_crc)
            if rr.ok:
                result.recovered.append(rr)
            else:
                result.skipped.append({"draft_id": info.draft_id, "code": rr.code, "message": rr.message})
        result.ok = not result.errors
        result.message = f"恢复 {len(result.recovered)} 份，去重/补索引 {len(result.reconciled)} 份，跳过 {len(result.skipped)} 份 / recovered={len(result.recovered)} reconciled={len(result.reconciled)} skipped={len(result.skipped)}"
        return result

    # ------------------------------------------------------------------ target validation
    def validate_name(self, name: Any) -> tuple[str, str]:
        "ZH: 校验单个记录名称；返回 (code, message)，code 为空表示合法。 EN: Validate one record name; returns (code, message); empty code means valid."
        if name is None:
            return "name_empty", "记录名称不能为空 / Recording name is required"
        if not isinstance(name, str):
            return "name_invalid", "记录名称必须是文本 / Recording name must be text"
        if name == "" or not name.strip():
            return "name_empty", "记录名称不能为空 / Recording name is required"
        if name != name.strip():
            return "name_whitespace", "名称首尾不能有空格 / Name must not start or end with whitespace"
        if name in (".", ".."):
            return "name_invalid", "名称不能是 . 或 .. / Name must not be . or .."
        if any(ch in _PATH_SEPARATORS for ch in name):
            return "name_path_separator", "名称不能包含路径分隔符 / Name must not contain path separators"
        if any(ch in _ILLEGAL_CHARS for ch in name):
            return "name_illegal_char", "名称包含非法字符（<>:\"|?* 或控制字符） / Name contains illegal characters"
        if name.endswith("."):
            return "name_trailing_dot", "名称不能以点结尾 / Name must not end with a dot"
        if name.endswith(" "):
            return "name_whitespace", "名称不能以空格结尾 / Name must not end with a space"
        stem = name.split(".")[0].strip().upper()
        if stem in _RESERVED_NAMES:
            return "name_reserved", f"名称是系统保留名 / Reserved system name: {name}"
        if len(name) > _MAX_NAME_CHARS:
            return "name_too_long", f"名称超过 {_MAX_NAME_CHARS} 字符 / Name exceeds {_MAX_NAME_CHARS} characters"
        return "", ""

    def suggest_available_name(self, parent: os.PathLike | str, name: str) -> str:
        "ZH: 重名时建议一个未占用的名称（name_2, name_3...），遵守长度限制。 EN: Suggest a free name on conflict (name_2, name_3...), respecting length limits."
        try:
            p = _abs_path(parent)
        except Exception:
            return ""
        base = str(name or "").strip() or "记录"
        for idx in range(2, 1000):
            suffix = f"_{idx}"
            stem = base[: max(1, _MAX_NAME_CHARS - len(suffix))] + suffix
            cand = p / stem
            if not os.path.lexists(cand) and not any(ch in _ILLEGAL_CHARS or ch in _PATH_SEPARATORS for ch in stem):
                if len(str(cand)) <= self.max_path_chars:
                    return stem
        return ""

    def validate_target(self, parent: Any, name: Any) -> TargetValidation:
        "ZH: 保存前校验父目录、名称、保留名、重名、只读、路径长度；不创建/修改任何文件。 EN: Validate parent/name/reserved/conflict/read-only/path length before saving; creates/modifies nothing."
        if parent is None or (isinstance(parent, str) and not parent.strip()):
            return TargetValidation(ok=False, code="parent_missing", message="请选择保存位置 / Choose a save location", status="invalid_target")
        parent_p = _abs_path(parent)
        code, msg = self.validate_name(name)
        base = TargetValidation(ok=False, parent=str(parent_p), name=str(name or ""))
        if code:
            base.code, base.message, base.status = code, msg, "invalid_target"
            return base
        name = str(name)
        if not parent_p.exists():
            base.code, base.message, base.status = "parent_missing", "保存位置不存在或移动盘已断开 / Save location missing or drive disconnected", "invalid_target"
            return base
        if _is_link_like(parent_p) and not parent_p.is_dir():
            base.code, base.message, base.status = "parent_missing", "保存位置不可用 / Save location unavailable", "invalid_target"
            return base
        if not parent_p.is_dir():
            base.code, base.message, base.status = "parent_not_directory", "保存位置不是文件夹 / Save location is not a directory", "invalid_target"
            return base
        writable = self.hooks.writable(parent_p) if self.hooks.writable is not None else os.access(parent_p, os.W_OK)
        if not writable:
            base.code, base.message, base.status = "parent_not_writable", "保存位置只读或不可写 / Save location is read-only or not writable", "invalid_target"
            return base
        target = parent_p / name
        base.target = str(target)
        if _is_within(target, self.drafts_dir):
            base.code, base.message, base.status = "target_in_drafts", "不能保存到应用私有草稿区 / Cannot save inside the private draft workspace", "invalid_target"
            return base
        if len(str(target)) > self.max_path_chars:
            base.code, base.message, base.status = "target_too_long", f"完整路径过长（限制 {self.max_path_chars} 字符） / Full path too long (limit {self.max_path_chars})", "invalid_target"
            return base
        if len(str(parent_p)) + _STAGING_PATH_OVERHEAD > 260:
            base.code, base.message, base.status = "path_too_long", "保存目录路径过长，无法安全创建临时发布目录 / Parent path too long for a safe staging directory", "invalid_target"
            return base
        if os.path.lexists(target):
            base.code, base.message, base.status = "name_conflict", "同名记录已存在，未覆盖原数据 / A record with this name already exists; nothing was overwritten", "conflict"
            base.suggested_name = self.suggest_available_name(parent_p, name)
            return base
        base.ok = True
        return base

    def validate_path(self, parent: Any, name: Any) -> TargetValidation:
        return self.validate_target(parent, name)

    # ------------------------------------------------------------------ target dedupe / cleanup
    def discard_preview(self, draft_ref: Any) -> DiscardPreview:
        "ZH: 放弃前展示板卡、时间、帧数、体积、不可恢复性与是否可放弃。 EN: Preview board, time, frames, size, irreversibility and discardability before discarding."
        meta = self._try_resolve_draft(draft_ref)
        if meta is None:
            did = draft_ref.draft_id if isinstance(draft_ref, DraftInfo) else str(draft_ref)
            return DiscardPreview(draft_id=str(did), owned=False, can_discard=False, code="draft_not_found", message="草稿不存在 / Draft not found")
        did = str(meta["draft_id"])
        info = self._meta_info(meta)
        pv = DiscardPreview(
            draft_id=did, directory=str(self.draft_dir(did)), owned=meta.get("instance_id") == self.instance_id,
            owner_live=info.owner_live, state=info.state, board=dict(meta.get("board") or {}),
            session=dict(meta.get("session") or {}), label=info.label or str(meta.get("suggested_name") or ""),
            started_utc=str(meta.get("started_utc") or meta.get("created_utc") or ""),
            duration_s=float(meta.get("duration_s") or 0.0), frames=int(meta.get("frames") or 0),
            data_bytes=int(meta.get("data_bytes") or 0), irreversible=True,
        )
        if info.state == STATE_DISCARDED:
            pv.code, pv.message = "draft_not_found", "草稿已放弃 / Draft already discarded"
            return pv
        if info.state == STATE_SAVED:
            pv.code, pv.message = "already_saved", "已保存记录请使用“清理已保存草稿”，不能当未保存草稿放弃 / Saved draft: use cleanup_saved_drafts instead"
            return pv
        allowed, code, msg = self._can_operate(meta)
        if not allowed:
            pv.code, pv.message = code, msg
            return pv
        if info.state in ACTIVE_STATES:
            w = self._bound_writer(did)
            if w is not None and not self._writer_state(w)["stopped"]:
                pv.code, pv.message = "recording_active", "正在录制，先结束录制 / Recording is active; stop it first"
                return pv
            if w is None and info.owner_live:
                probe = _analyse_directory(self.draft_dir(did), verify_crc=False)
                # An empty claim without a manifest means RecordingWriter never started: safe to abort.
                if not probe.complete and meta.get("state") != STATE_ORGANIZING and probe.manifest_present:
                    pv.code, pv.message = "recording_active", "录制可能仍在进行，未确认写入已结束 / Writer may still be active"
                    return pv
        if info.state == STATE_EMPTY:
            pv.can_discard = True
            return pv
        pv.can_discard = True
        return pv

    def abort_draft(self, draft_ref: Any) -> DiscardResult:
        "ZH: 开始录制失败时的快速放弃：仅限本实例、无活动写入器、未产生正式数据的自有草稿（不要求 confirm）。 EN: Abort a failed start: only this instance's draft with no active writer and no formal data (no confirm needed)."
        meta = self._try_resolve_draft(draft_ref)
        if meta is None:
            did = draft_ref.draft_id if isinstance(draft_ref, DraftInfo) else str(draft_ref)
            return DiscardResult(ok=False, code="draft_not_found", message="草稿不存在 / Draft not found", draft_id=str(did))
        did = str(meta["draft_id"])
        if meta.get("instance_id") != self.instance_id:
            return DiscardResult(ok=False, code="instance_alive", message="只能中止本实例创建的草稿 / Only this instance's draft can be aborted", draft_id=did)
        if str(meta.get("state") or "") not in (STATE_RECORDING, STATE_ORGANIZING):
            return DiscardResult(ok=False, code="draft_not_ready", message="仅未完成的录制草稿可中止 / Only an unfinished recording draft can be aborted", draft_id=did)
        w = self._bound_writer(did)
        if w is not None and not self._writer_state(w)["stopped"]:
            return DiscardResult(ok=False, code="recording_active", message="写入器仍在运行，请先 close() / Writer is still active; close it first", draft_id=did)
        probe = _analyse_directory(self.draft_dir(did), verify_crc=False)
        if probe.manifest_present and (probe.frames > 0 or probe.frames_bytes > 0):
            return DiscardResult(ok=False, code="draft_has_data", message="草稿已有录制数据，请用放弃确认或恢复流程 / Draft already has data; use discard with confirmation or recovery", draft_id=did)
        try:
            removed = _safe_remove_tree(self.draft_dir(did), self.drafts_dir, require_prefix=DRAFT_PREFIX, exact_parent=self.drafts_dir)
            mp = self._meta_path(did)
            if mp.exists():
                mp.unlink(); removed.append(str(mp))
        except Exception as exc:
            return DiscardResult(ok=False, code="abort_failed", message=f"中止草稿失败 / Failed to abort draft: {exc}", draft_id=did)
        with self._lock:
            self._writers.pop(did, None)
        return DiscardResult(ok=True, code="aborted", message="已清理未开始的草稿 / Unstarted draft aborted", draft_id=did, removed=True, removed_files=removed)

    def discard_draft(self, draft_ref: Any, *, confirm: bool = False) -> DiscardResult:
        "ZH: 明确放弃（confirm=True）并仅清理自有草稿目录与元数据；绝不删除正式记录、其他草稿或外部目录。 EN: Explicit discard (confirm=True) removes only this owned draft dir and metadata; never formal records, other drafts or external dirs."
        preview = self.discard_preview(draft_ref)
        did = preview.draft_id
        if not preview.can_discard:
            code = preview.code or "cannot_discard"
            result_code = "confirmation_required" if code == "confirmation_required" else code
            return DiscardResult(ok=False, code=result_code, message=preview.message or "不能放弃 / Cannot discard", draft_id=did, preview=preview)
        if not confirm:
            return DiscardResult(ok=False, code="confirmation_required",
                                 message="放弃不可恢复，需明确确认 / Discard is irreversible and requires explicit confirmation",
                                 draft_id=did, preview=preview)
        meta = self._try_resolve_draft(did)
        if meta is None:
            return DiscardResult(ok=False, code="draft_not_found", message="草稿不存在 / Draft not found", draft_id=did, preview=preview)
        removed_files: list[str] = []
        try:
            removed_files = _safe_remove_tree(self.draft_dir(did), self.drafts_dir, require_prefix=DRAFT_PREFIX, exact_parent=self.drafts_dir)
        except StoreSafetyError as exc:
            return DiscardResult(ok=False, code="unsafe_path", message=str(exc), draft_id=did, preview=preview)
        except Exception as exc:
            return DiscardResult(ok=False, code="discard_failed", message=f"清理草稿目录失败 / Failed to remove draft dir: {exc}", draft_id=did, preview=preview)
        try:
            mp = self._meta_path(did)
            if mp.exists():
                mp.unlink()
                removed_files.append(str(mp))
        except OSError as exc:
            return DiscardResult(ok=False, code="discard_metadata_failed", message=f"草稿文件已清理但元数据删除失败，可重试 / Draft files removed but metadata unlink failed: {exc}", draft_id=did, preview=preview, removed_files=removed_files)
        with self._lock:
            self._writers.pop(did, None)
        return DiscardResult(ok=True, code="discarded", message="已放弃本次草稿，不影响其他记录 / Draft discarded without touching other records",
                             draft_id=did, removed=True, removed_files=removed_files, preview=preview)

    def cleanup_saved_drafts(self) -> CleanupResult:
        "ZH: 仅回收已保存草稿的私有草稿目录；正式记录与最近索引保持不变；索引待重试时保留元数据。 EN: Reclaim saved draft dirs only; formal records/recent index unchanged; keep metadata when index retry pending."
        res = CleanupResult(ok=True)
        if not self.meta_dir.exists():
            return res
        for mp in sorted(self.meta_dir.glob("*.json"), key=lambda p: p.name):
            did = mp.stem
            try:
                meta = self._load_meta(did)
            except Exception as exc:
                res.skipped.append({"draft_id": did, "code": "metadata_invalid", "message": str(exc)})
                continue
            if meta.get("state") != STATE_SAVED:
                continue
            allowed, code, msg = self._can_operate(meta)
            if not allowed:
                res.skipped.append({"draft_id": did, "code": code, "message": msg})
                continue
            info = self._meta_info(meta)
            ddir = self.draft_dir(did)
            freed = 0
            if ddir.exists():
                try:
                    with os.scandir(ddir) as it:
                        for e in it:
                            if e.is_file(follow_symlinks=False):
                                try:
                                    freed += e.stat(follow_symlinks=False).st_size
                                except OSError:
                                    pass
                    _safe_remove_tree(ddir, self.drafts_dir, require_prefix=DRAFT_PREFIX, exact_parent=self.drafts_dir)
                    res.removed_drafts.append(did)
                except Exception as exc:
                    res.skipped.append({"draft_id": did, "code": "cleanup_failed", "message": str(exc)})
                    continue
            res.freed_bytes += freed
            if meta.get("index_state") == INDEX_PENDING:
                meta["draft_cleaned"] = True
                try:
                    self._write_meta(meta)
                except Exception:
                    pass
                res.kept_meta_pending.append(did)
            else:
                try:
                    mp.unlink()
                    res.removed_meta.append(did)
                except OSError as exc:
                    res.skipped.append({"draft_id": did, "code": "cleanup_metadata_failed", "message": str(exc)})
        return res

    # ------------------------------------------------------------------ publish internals
    def _free_bytes(self, path: Path) -> Optional[int]:
        if self.hooks.free_bytes is not None:
            try:
                val = self.hooks.free_bytes(path)
                return None if val is None else int(val)
            except Exception:
                return None
        try:
            return int(shutil.disk_usage(str(path)).free)
        except OSError:
            return None

    def _volume_of(self, path: Path) -> str:
        if self.hooks.volume_of is not None:
            try:
                return str(self.hooks.volume_of(path))
            except Exception:
                return "unknown"
        try:
            return str(os.stat(path).st_dev)
        except OSError:
            return str(Path(path).anchor)

    def _copy_file(self, src: Path, dst: Path) -> None:
        if self.hooks.copy_file is not None:
            self.hooks.copy_file(src, dst)
            return
        with open(src, "rb") as fi, open(dst, "xb") as fo:
            while True:
                chunk = fi.read(1024 * 1024)
                if not chunk:
                    break
                fo.write(chunk)
            fo.flush()
            os.fsync(fo.fileno())

    def _create_staging(self, parent: Path, recording_id: str) -> Path:
        for _ in range(32):
            name = f"{STAGE_PREFIX}{recording_id[:10]}_{secrets.token_hex(4)}.tmp"
            p = parent / name
            try:
                os.mkdir(p)
                return p
            except FileExistsError:
                continue
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EPERM):
                    raise _PublishError("parent_not_writable", "目标目录不可写 / Target directory is not writable") from exc
                if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                    raise _PublishError("insufficient_space", "目标磁盘空间不足 / Not enough space on target volume") from exc
                raise _PublishError("staging_failed", f"无法创建临时发布目录 / Cannot create staging dir: {exc}") from exc
        raise _PublishError("staging_failed", "无法创建唯一临时发布目录 / Could not create unique staging dir")

    def _list_publish_files(self, source_dir: Path) -> list[str]:
        if not _dir_regular(source_dir):
            raise _PublishError("source_invalid", "源目录不可用或为链接 / Source directory unavailable or is a link")
        names: list[str] = []
        try:
            with os.scandir(source_dir) as it:
                for entry in it:
                    name = entry.name
                    if name in (PROVENANCE_NAME, STAGE_MARKER) or name.startswith(".ar_"):
                        continue
                    if _is_link_like(entry.path):
                        raise _PublishError("unsupported_link", f"记录目录包含链接，拒绝复制 / Record contains a link: {name}")
                    if entry.is_dir(follow_symlinks=False):
                        raise _PublishError("unsupported_entry", f"记录目录包含子目录，拒绝复制 / Record contains a subdirectory: {name}")
                    if entry.is_file(follow_symlinks=False):
                        names.append(name)
        except _PublishError:
            raise
        except OSError as exc:
            raise _PublishError("source_unreadable", f"无法读取源目录 / Cannot read source directory: {exc}") from exc
        for req in ("manifest.json", "frames.bin", "index.jsonl"):
            if req not in names:
                raise _PublishError("source_incomplete", f"源记录缺少 {req} / Source record missing {req}")
        if "temps.jsonl" not in names:
            raise _PublishError("source_incomplete", "源记录缺少 temps.jsonl / Source record missing temps.jsonl")
        return sorted(names)

    def _source_total_bytes(self, source_dir: Path) -> int:
        total = 0
        try:
            with os.scandir(source_dir) as it:
                for e in it:
                    if e.is_file(follow_symlinks=False):
                        try:
                            total += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
        except OSError:
            pass
        return total + 4096

    def _provenance_doc(self, *, operation: str, recording_id: str, source_recording_id: str,
                        source_kind: str, incomplete: bool, frames: int, manifest: Mapping[str, Any],
                        draft_meta: Optional[Mapping[str, Any]], source_dir: Path) -> dict:
        board = dict(manifest.get("board") or {}) if isinstance(manifest.get("board"), Mapping) else {}
        session = dict(manifest.get("session") or {}) if isinstance(manifest.get("session"), Mapping) else {}
        if draft_meta is not None:
            if not board:
                board = dict(draft_meta.get("board") or {})
            if not session:
                session = dict(draft_meta.get("session") or {})
        return {
            "schema": SCHEMA,
            "format": recmod.SCHEMA,
            "recording_id": recording_id,
            "draft_id": str(draft_meta.get("draft_id")) if draft_meta is not None else "",
            "operation": operation,
            "source_kind": source_kind,
            "source_recording_id": source_recording_id or "",
            "source_path": str(source_dir) if operation == "save_as" else "",
            "instance_id": self.instance_id,
            "saved_utc": _now_iso(self._now()),
            "incomplete": bool(incomplete),
            "recovered_from": str(draft_meta.get("recovered_from") or "") if draft_meta is not None else "",
            "frames": int(frames),
            "app_version": manifest.get("app_version"),
            "board": board,
            "session": session,
        }

    def _publish_rename(self, staging: Path, target: Path, parent: Path, recording_id: str) -> None:
        "ZH: 原子发布：目标存在则冲突；Windows 原生 rename 不覆盖；POSIX 用目录锁串行化检查+rename。 EN: Atomic publish: conflict if target exists; Windows rename never overwrites; POSIX serializes check+rename with a directory lock."
        if os.path.lexists(target):
            raise _PublishConflict()
        if os.name == "nt":
            try:
                os.rename(staging, target)
            except FileExistsError as exc:
                raise _PublishConflict() from exc
            except OSError as exc:
                if os.path.lexists(target):
                    raise _PublishConflict() from exc
                raise _PublishError("publish_failed", f"原子发布失败 / Atomic publish failed: {exc}") from exc
            return
        lock_path = parent / ".arrayreader_publish.lock"
        fh = None
        try:
            try:
                fh = _acquire_lock_file(lock_path, timeout=15.0)
            except Exception as exc:
                raise _PublishError("publish_lock_failed", f"无法锁定目标目录 / Cannot lock target directory: {exc}") from exc
            if os.path.lexists(target):
                raise _PublishConflict()
            try:
                os.rename(staging, target)
            except FileExistsError as exc:
                raise _PublishConflict() from exc
            except OSError as exc:
                if os.path.lexists(target):
                    raise _PublishConflict() from exc
                raise _PublishError("publish_failed", f"原子发布失败 / Atomic publish failed: {exc}") from exc
        finally:
            if fh is not None:
                _release_lock_file(fh)
            try:
                if lock_path.exists() and not os.path.lexists(target):
                    lock_path.unlink()
            except OSError:
                pass

    def _publish_tree(self, *, source_dir: Path, parent: Any, name: Any, operation: str,
                      recording_id: str, source_recording_id: str = "", source_kind: str = "ready",
                      report: Optional[VerificationReport] = None, draft_meta: Optional[Mapping[str, Any]] = None,
                      cross_volume: Optional[bool] = None, verify_crc: bool = True,
                      expected_frames: Optional[int] = None, expect_incomplete: Optional[bool] = None) -> "_PublishOutcome":
        tv = self.validate_target(parent, name)
        if not tv.ok:
            return _PublishOutcome(ok=False, status=tv.status or "invalid_target", code=tv.code, message=tv.message,
                                   suggested_name=tv.suggested_name, details=tv.to_dict())
        parent_p = Path(tv.parent)
        target = Path(tv.target)
        source_dir = _abs_path(source_dir)
        if _is_within(target, source_dir) or _is_within(parent_p, source_dir):
            return _PublishOutcome(ok=False, status="invalid_target", code="target_inside_source",
                                   message="保存位置不能位于源记录/草稿内部 / Target must not be inside the source")
        if cross_volume is None:
            mode = "cross_volume" if self._volume_of(source_dir) != self._volume_of(parent_p) else "same_volume"
        else:
            mode = "cross_volume" if bool(cross_volume) else "same_volume"
        need = self._source_total_bytes(source_dir)
        free = self._free_bytes(parent_p)
        if free is not None and free < need + self.space_margin_bytes:
            return _PublishOutcome(ok=False, status="failed", code="insufficient_space",
                                   message=f"目标磁盘空间不足：需要约 {need} 字节（另留 {self.space_margin_bytes} 字节余量），可用 {free} 字节 / Not enough space: need ~{need}+{self.space_margin_bytes}, free {free}",
                                   mode=mode, details={"required_bytes": need, "free_bytes": free,
                                                       "space_margin_bytes": self.space_margin_bytes})
        staging: Optional[Path] = None
        marker_written = False
        bytes_copied = 0
        try:
            staging = self._create_staging(parent_p, recording_id)
            _write_json_file(staging / STAGE_MARKER, {"schema": SCHEMA, "recording_id": recording_id,
                                                      "target": str(target), "instance_id": self.instance_id,
                                                      "created_utc": _now_iso(self._now())})
            marker_written = True
            staged_manifest: dict = {}
            if source_kind == "incomplete":
                scan = _scan_prefix_files(source_dir, verify_crc=verify_crc)
                if not scan.manifest_ok or not scan.manifest:
                    raise _PublishError("manifest_unreadable", "草稿清单不可读，无法保存不完整记录 / Draft manifest unreadable")
                if not scan.rows:
                    raise _PublishError("no_recoverable_frames", "没有可保存的完整帧 / No recoverable frames")
                n_frames = len(scan.rows)
                if expected_frames is not None and expected_frames != n_frames:
                    raise _PublishError("verify_failed", f"帧数不一致 / Frame count mismatch: {expected_frames} != {n_frames}")
                self._materialize_incomplete(
                    staging, source_dir, scan, draft_id=str(draft_meta.get("draft_id") if draft_meta else ""),
                    recording_id=recording_id, recovered_from=str(draft_meta.get("recovered_from") if draft_meta else ""),
                    now=self._now(), manifest_status="incomplete",
                )
                # remove marker before analysis? analysis ignores extra files
                staged_manifest = _read_json_file(staging / "manifest.json")
                bytes_copied += sum((staging / n).stat().st_size for n in ("manifest.json", "frames.bin", "index.jsonl", "temps.jsonl") if (staging / n).exists())
                expected_incomplete = True
            else:
                files = self._list_publish_files(source_dir)
                for fname in files:
                    try:
                        self._copy_file(source_dir / fname, staging / fname)
                    except OSError as exc:
                        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                            raise _PublishError("insufficient_space", "复制过程中目标磁盘已满 / Target volume filled during copy") from exc
                        if exc.errno in (errno.EACCES, errno.EPERM):
                            raise _PublishError("target_not_writable", f"复制目标不可写 / Target not writable during copy: {exc}") from exc
                        raise _PublishError("copy_failed", f"复制失败 / Copy failed: {exc}") from exc
                    bytes_copied += (staging / fname).stat().st_size
                staged_manifest = _read_json_file(staging / "manifest.json")
                if not isinstance(staged_manifest, dict):
                    raise _PublishError("verify_failed", "发布的清单不是对象 / Published manifest is not an object")
                n_frames = int(report.prefix_frames if report is not None else 0)
                if expected_frames is not None and expected_frames != n_frames:
                    raise _PublishError("verify_failed", f"帧数不一致 / Frame count mismatch: {expected_frames} != {n_frames}")
                expected_incomplete = bool(expect_incomplete) if expect_incomplete is not None else (staged_manifest.get("status") != "complete")
                # Compare copied metadata bytes with source | ZH: 校验复制后的清单/索引/温度与源文件一致
                for fname in ("manifest.json", "index.jsonl", "temps.jsonl"):
                    if (source_dir / fname).exists():
                        if _sha256_file(source_dir / fname) != _sha256_file(staging / fname):
                            raise _PublishError("verify_failed", f"复制内容与源不一致 / Copied {fname} differs from source")
            prov = self._provenance_doc(operation=operation, recording_id=recording_id,
                                        source_recording_id=source_recording_id, source_kind=source_kind,
                                        incomplete=bool(expected_incomplete), frames=n_frames,
                                        manifest=staged_manifest, draft_meta=draft_meta, source_dir=source_dir)
            _write_json_file(staging / PROVENANCE_NAME, prov)
            try:
                prov_back = _read_json_file(staging / PROVENANCE_NAME)
            except Exception as exc:
                raise _PublishError("verify_failed", f"保存来源文件不可读 / Provenance unreadable: {exc}") from exc
            if not isinstance(prov_back, dict) or prov_back.get("recording_id") != recording_id or prov_back.get("schema") != SCHEMA:
                raise _PublishError("verify_failed", "保存来源校验失败 / Provenance verification failed")
            # Verify staged tree | ZH: 校验暂存目录
            staged_report = _analyse_directory(staging, verify_crc=verify_crc)
            if expected_incomplete:
                staged_ok = bool(
                    staged_report.manifest_ok and staged_report.index_ok and staged_report.frames_ok
                    and staged_report.crc_ok and staged_report.counts_ok and staged_report.temps_ok
                    and staged_report.prefix_frames == n_frames and staged_manifest.get("status") == "incomplete"
                )
            else:
                staged_ok = bool(staged_report.complete and staged_report.prefix_frames == n_frames)
            if not staged_ok:
                raise _PublishError("verify_failed", "发布前完整性校验失败 / Integrity verification failed before publish",
                                    details={"errors": staged_report.errors, "prefix_frames": staged_report.prefix_frames,
                                             "index_ok": staged_report.index_ok, "frames_ok": staged_report.frames_ok,
                                             "counts_ok": staged_report.counts_ok, "temps_ok": staged_report.temps_ok})
            try:
                (staging / STAGE_MARKER).unlink()
                marker_written = False
            except OSError as exc:
                raise _PublishError("publish_failed", f"无法移除临时标记 / Cannot remove staging marker: {exc}") from exc
            self._publish_rename(staging, target, parent_p, recording_id)
            staging = None
            return _PublishOutcome(ok=True, status="saved", target=str(target), mode=mode,
                                   bytes_copied=bytes_copied, frames=n_frames, incomplete=bool(expected_incomplete),
                                   details={"staging_removed": True, "verified": True,
                                            "volume": {"source": self._volume_of(source_dir), "target": self._volume_of(parent_p)}})
        except _PublishConflict:
            if staging is not None:
                self._cleanup_staging(staging, parent_p, recording_id, marker_written)
            suggested = self.suggest_available_name(parent_p, str(name))
            return _PublishOutcome(ok=False, status="conflict", code="name_conflict",
                                   message="同名记录已存在，未覆盖原数据 / Target already exists; nothing was overwritten",
                                   suggested_name=suggested, mode=mode, bytes_copied=bytes_copied,
                                   details={"target": str(target)})
        except _PublishError as exc:
            if staging is not None:
                self._cleanup_staging(staging, parent_p, recording_id, marker_written)
            return _PublishOutcome(ok=False, status=exc.status, code=exc.code, message=exc.message,
                                   mode=mode, bytes_copied=bytes_copied, details=dict(exc.details))
        except OSError as exc:
            if staging is not None:
                self._cleanup_staging(staging, parent_p, recording_id, marker_written)
            code = "insufficient_space" if exc.errno in (errno.ENOSPC, errno.EDQUOT) else "publish_failed"
            return _PublishOutcome(ok=False, status="failed", code=code, message=f"发布失败 / Publish failed: {exc}",
                                   mode=mode, bytes_copied=bytes_copied)
        finally:
            if staging is not None and staging.exists():
                self._cleanup_staging(staging, parent_p, recording_id, marker_written)

    def _cleanup_staging(self, staging: Path, parent: Path, recording_id: str, marker_written: bool) -> None:
        try:
            # Only ever reached for a staging directory created in this call; still validate name/parent and links.
            if staging.name.startswith(STAGE_PREFIX) and staging.parent == parent and staging.exists() and not _is_link_like(staging):
                _safe_remove_tree(staging, parent, require_prefix=STAGE_PREFIX, exact_parent=parent)
        except Exception:
            pass

    def _materialize_incomplete(self, dest: Path, source: Path, scan: _PrefixScan, *, draft_id: str,
                                recording_id: str, recovered_from: str, now: float,
                                manifest_status: str = "incomplete") -> None:
        "ZH: 从已验证前缀生成规范化文件（丢弃未索引尾字节、补全清单计数与中断标记）。 EN: Materialize a normalized incomplete recording from the verified prefix."
        manifest = dict(scan.manifest or {})
        n = len(scan.rows)
        counts = dict(manifest.get("counts") or {})
        counts.update({
            "frames": n, "data_frames": n, "index_rows": n, "index_lines": n,
            "temp_events": scan.temps_count,
        })
        manifest["counts"] = counts
        manifest["schema"] = manifest.get("schema") or recmod.SCHEMA
        manifest["status"] = manifest_status
        if not manifest.get("ended_utc"):
            manifest["ended_utc"] = _iso_from_ns(int(now * 1e9))
        if not manifest.get("end_reason"):
            manifest["end_reason"] = "recovered" if recovered_from else "interrupted"
        rec = dict(manifest.get("recovery") or {})
        rec.update({
            "in_progress": False,
            "recoverable_prefix": True,
            "incomplete": True,
            "recovered_utc": _iso_from_ns(int(now * 1e9)),
            "dropped_tail_bytes": max(0, scan.frames_size - scan.prefix_end),
            "original_draft_id": recovered_from,
            "recovered_from": recovered_from,
        })
        manifest["recovery"] = rec
        manifest["integrity"] = {
            "index_matches": True, "ok": True, "frames": n, "index_rows": n,
            "crc_checked_on_read": True, "prefix_only": True, "complete": False,
        }
        manifest["store"] = {
            "schema": SCHEMA, "draft_id": draft_id, "recording_id": recording_id,
            "incomplete": True, "recovered_from": recovered_from,
            "saved_utc": _iso_from_ns(int(now * 1e9)),
        }
        _write_json_file(dest / "manifest.json", manifest)
        with open(source / "frames.bin", "rb") as fi, open(dest / "frames.bin", "xb") as fo:
            for row in scan.rows:
                fi.seek(int(row["offset"]))
                blob = fi.read(int(row["len"]))
                if len(blob) != int(row["len"]):
                    raise OSError("short read while materializing frames")
                fo.write(blob)
            fo.flush()
            os.fsync(fo.fileno())
        with open(dest / "index.jsonl", "x", encoding="utf-8", newline="\n") as fh:
            for line in scan.raw_index_lines:
                text = line if line.endswith("\n") else line + "\n"
                fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        with open(dest / "temps.jsonl", "x", encoding="utf-8", newline="\n") as fh:
            for line in scan.temps_lines:
                text = line if line.endswith("\n") else line + "\n"
                fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())

    # ------------------------------------------------------------------ save / save-as
    def _in_progress_guard(self, draft_id: str) -> bool:
        with self._lock:
            if draft_id in self._saving:
                return False
            self._saving.add(draft_id)
            return True

    def _release_save_guard(self, draft_id: str) -> None:
        with self._lock:
            self._saving.discard(draft_id)

    def _save_failure(self, meta: Optional[dict], *, status: str, code: str, message: str, prev_state: str = "",
                      target: str = "", suggested: str = "", details: Optional[dict] = None,
                      draft_id: str = "", recording_id: str = "") -> SaveResult:
        if meta is not None:
            now_ns = self._now_ns()
            meta["state"] = prev_state or STATE_READY
            meta["last_error"] = f"{code}: {message}"[:500]
            lp = dict(meta.get("last_publish") or {})
            lp.update({"state": "failed", "error": code, "target": target or lp.get("target", "")})
            meta["last_publish"] = lp
            meta["updated_ns"] = now_ns
            meta["updated_utc"] = _iso_from_ns(now_ns)
            try:
                self._write_meta(meta)
            except Exception:
                pass
            draft_id = draft_id or str(meta.get("draft_id") or "")
        return SaveResult(ok=False, status=status, code=code, message=message, draft_id=draft_id,
                          recording_id=recording_id, target_path="", conflict=(code == "name_conflict"),
                          suggested_name=suggested, retryable=True, details=details or {})

    def save_draft(self, draft_ref: Any, parent: Any, name: Any, *, allow_incomplete: bool = False,
                   index: bool = True, expected_etag: Optional[str] = None,
                   cleanup_draft: bool = False, cross_volume: Optional[bool] = None,
                   verify_crc: bool = True) -> SaveResult:
        """ZH: 显式保存待保存草稿到用户选择的父目录+名称；失败保留草稿可重试，绝不覆盖；索引失败返回已保存待重试。

        EN: Explicitly save a pending draft into the chosen parent+name. Failures keep the draft retryable and never
        overwrite existing data. A recent-index failure returns saved-but-index-pending without recopying.
        """
        meta = self._try_resolve_draft(draft_ref)
        if meta is None:
            did = draft_ref.draft_id if isinstance(draft_ref, DraftInfo) else str(draft_ref)
            return SaveResult(ok=False, status="failed", code="draft_not_found", message=f"草稿不存在 / Draft not found: {did}", draft_id=str(did))
        did = str(meta["draft_id"])
        recording_id = str(meta.get("recording_id") or "")
        allowed, code, msg = self._can_operate(meta)
        if not allowed:
            return SaveResult(ok=False, status="failed", code=code, message=msg, draft_id=did, recording_id=recording_id)
        state = str(meta.get("state") or "")
        if state == STATE_DISCARDED:
            return SaveResult(ok=False, status="failed", code="draft_not_found",
                              message="草稿已放弃 / Draft was discarded", draft_id=did, recording_id=recording_id)
        if state == STATE_SAVING and self._owner_live(meta):
            return SaveResult(ok=False, status="failed", code="draft_not_ready",
                              message="草稿正在保存 / Draft is being saved", draft_id=did, recording_id=recording_id)
        if state == STATE_SAVED:
            return SaveResult(ok=False, status="failed", code="already_saved", message="已保存；如需另存请使用另存为 / Already saved; use save_as for another copy",
                              draft_id=did, recording_id=recording_id, target_path=str(meta.get("saved_path") or ""),
                              suggested_name=self.suggest_available_name(parent, name) if parent and name else "")
        if state == STATE_EMPTY:
            return SaveResult(ok=False, status="failed", code="zero_frames", message="未收到可录制的数据，不生成空正式记录 / No frames captured; no empty formal record",
                              draft_id=did, recording_id=recording_id)
        if not self._in_progress_guard(did):
            return SaveResult(ok=False, status="failed", code="draft_busy", message="该草稿正在保存 / Draft save already in progress", draft_id=did, recording_id=recording_id)
        try:
            # Evaluate readiness before target validation for interrupted/active states | ZH: 就绪与状态判定
            w = self._bound_writer(did)
            report = self._evaluate_draft(meta, writer=w, verify_crc=verify_crc)
            prev_state = report.state
            source_kind = ""
            expect_incomplete = False
            if report.state == STATE_EMPTY or (state == STATE_READY and report.empty_content):
                return SaveResult(ok=False, status="failed", code="zero_frames",
                                  message="未收到可录制的数据，不生成空正式记录 / No frames captured; no empty formal record",
                                  draft_id=did, recording_id=recording_id)
            if state in ACTIVE_STATES:
                if report.state == STATE_READY and report.complete:
                    # writer finished but finalize not called; allow full verified save as ready
                    source_kind, expect_incomplete = "ready", False
                elif report.state == STATE_INTERRUPTED and allow_incomplete and report.recoverable_prefix:
                    source_kind, expect_incomplete = "incomplete", True
                else:
                    code = "recording_active" if report.owner_live and report.state in ACTIVE_STATES else "draft_interrupted"
                    msg = ("录制尚未结束并整理 / Recording has not been finalized" if report.state in ACTIVE_STATES
                           else "草稿处于中断状态，需先检查/恢复，或显式 allow_incomplete / Draft is interrupted; recover or pass allow_incomplete=True")
                    return self._save_failure(meta, status="not_ready", code=code, message=msg, prev_state=str(meta.get("state") or ""), draft_id=did, recording_id=recording_id)
            elif state == STATE_READY or report.state == STATE_READY:
                if report.state == STATE_READY and report.ok:
                    source_kind, expect_incomplete = "ready", False
                elif report.complete and not report.incomplete:
                    source_kind, expect_incomplete = "ready", False
                else:
                    self._save_failure(meta, status="failed", code="draft_verify_failed",
                                       message="草稿完整性校验失败，已标记中断待检查 / Draft integrity check failed; marked interrupted",
                                       prev_state=STATE_INTERRUPTED, draft_id=did, recording_id=recording_id)
                    return SaveResult(ok=False, status="failed", code="draft_verify_failed",
                                      message="草稿完整性校验失败，已标记中断待检查 / Draft integrity check failed; marked interrupted",
                                      draft_id=did, recording_id=recording_id, details={"errors": list(report.errors)})
            elif state == STATE_INTERRUPTED or report.state == STATE_INTERRUPTED:
                if not allow_incomplete:
                    return self._save_failure(meta, status="not_ready", code="draft_interrupted",
                                              message="草稿为中断状态，默认不能保存；请先检查/恢复，或显式允许保存不完整记录 / Interrupted draft requires inspection/recovery or explicit allow_incomplete=True",
                                              prev_state=STATE_INTERRUPTED, draft_id=did, recording_id=recording_id)
                if not report.recoverable_prefix or report.prefix_frames <= 0:
                    return self._save_failure(meta, status="failed", code="no_recoverable_frames",
                                              message="没有可恢复的完整帧 / No recoverable complete frames",
                                              prev_state=STATE_INTERRUPTED, draft_id=did, recording_id=recording_id)
                source_kind = "incomplete"
                expect_incomplete = True
            else:
                return self._save_failure(meta, status="not_ready", code="draft_not_ready",
                                          message="草稿尚未整理完成 / Draft is not finalized", prev_state=state, draft_id=did, recording_id=recording_id)
            if not source_kind:
                return self._save_failure(meta, status="not_ready", code="draft_not_ready",
                                          message="草稿尚未整理完成 / Draft is not finalized", prev_state=prev_state,
                                          draft_id=did, recording_id=recording_id)
            expected_frames = report.prefix_frames
            # Validate target after readiness | ZH: 目标校验
            tv = self.validate_target(parent, name)
            if not tv.ok:
                return self._save_failure(meta, status=tv.status or "invalid_target", code=tv.code, message=tv.message,
                                          prev_state=prev_state, target=tv.target, suggested=tv.suggested_name,
                                          draft_id=did, recording_id=recording_id, details=tv.to_dict())
            # Persist saving state + target for crash dedupe before copying | ZH: 写入保存中状态与目标（崩溃去重）
            now_ns = self._now_ns()
            old_meta = dict(meta)
            lp = {"state": "saving", "target": tv.target, "operation": "save", "recording_id": recording_id,
                  "started_utc": _iso_from_ns(now_ns), "incomplete": expect_incomplete}
            meta.update({"state": STATE_SAVING, "last_publish": lp, "last_error": "",
                         "updated_ns": now_ns, "updated_utc": _iso_from_ns(now_ns)})
            try:
                self._write_meta(meta)
            except Exception as exc:
                meta.clear(); meta.update(old_meta)
                return self._save_failure(meta, status="failed", code="metadata_write_failed",
                                          message=f"无法写入草稿元数据 / Cannot write draft metadata: {exc}",
                                          prev_state=prev_state, target=tv.target, draft_id=did, recording_id=recording_id)
            outcome = self._publish_tree(source_dir=self.draft_dir(did), parent=parent, name=name, operation="save",
                                         recording_id=recording_id, source_kind=source_kind, report=report,
                                         draft_meta=meta, cross_volume=cross_volume, verify_crc=verify_crc,
                                         expected_frames=expected_frames, expect_incomplete=expect_incomplete)
            if not outcome.ok:
                return self._save_failure(meta, status=outcome.status, code=outcome.code, message=outcome.message,
                                          prev_state=prev_state, target=tv.target, suggested=outcome.suggested_name,
                                          details=outcome.details, draft_id=did, recording_id=recording_id)
            return self._finish_save_success(meta, outcome, operation="save", draft_id=did, recording_id=recording_id,
                                             index=index, expected_etag=expected_etag, cleanup_draft=cleanup_draft,
                                             draft_cleaned_flag=False, source_recording_id="")
        finally:
            self._release_save_guard(did)

    def _finish_save_success(self, meta: dict, outcome: "_PublishOutcome", *, operation: str,
                             draft_id: str, recording_id: str, index: bool,
                             expected_etag: Optional[str], cleanup_draft: bool,
                             draft_cleaned_flag: bool, source_recording_id: str) -> SaveResult:
        now_ns = self._now_ns()
        target = outcome.target
        target_p = _abs_path(target)
        summary = _inspect_record_dir(target_p)
        meta.update({
            "state": STATE_SAVED,
            "saved_path": target,
            "saved_utc": _iso_from_ns(now_ns),
            "frames": outcome.frames,
            "data_bytes": outcome.bytes_copied,
            "incomplete": bool(outcome.incomplete),
            "index_state": INDEX_PENDING,
            "index_error": "",
            "last_error": "",
            "updated_ns": now_ns,
            "updated_utc": _iso_from_ns(now_ns),
        })
        lp = dict(meta.get("last_publish") or {})
        lp.update({"state": "published", "target": target, "operation": operation,
                   "recording_id": recording_id, "published_utc": _iso_from_ns(now_ns),
                   "incomplete": bool(outcome.incomplete)})
        meta["last_publish"] = lp
        meta["verification"] = dict(meta.get("verification") or {},
                                    saved=True, verified_copy=True, mode=outcome.mode,
                                    bytes=outcome.bytes_copied, incomplete=bool(outcome.incomplete))
        meta_write_warning = ""
        try:
            self._write_meta(meta)
        except Exception as exc:
            meta_write_warning = f"metadata_write_failed: {exc}"
        index_status = "skipped"
        index_error = ""
        pending = False
        index_etag = ""
        if index:
            entry = self._build_entry(target_p, origin=("saved" if operation == "save" else "save_as"),
                                      summary=summary, extra={"draft_id": draft_id, "recording_id": recording_id,
                                                              "incomplete": bool(outcome.incomplete),
                                                              "recovered_from": meta.get("recovered_from", ""),
                                                              "mode": outcome.mode})
            try:
                res = self._index_upsert_entries([entry], expected_etag=expected_etag)
            except Exception as exc:
                res = IndexWriteResult(ok=False, code="index_failed", message=str(exc))
            if res.ok:
                index_status = INDEX_SYNCED
                meta["index_state"] = INDEX_SYNCED
                meta["index_error"] = ""
                index_etag = res.etag
            else:
                index_status = INDEX_PENDING
                index_error = res.message or res.code
                pending = True
                meta["index_state"] = INDEX_PENDING
                meta["index_error"] = index_error
                index_etag = ""
            try:
                self._write_meta(meta)
            except Exception as exc:
                meta_write_warning = meta_write_warning or f"metadata_write_failed: {exc}"
        else:
            meta["index_state"] = ""
            try:
                self._write_meta(meta)
            except Exception as exc:
                meta_write_warning = meta_write_warning or f"metadata_write_failed: {exc}"
        draft_cleaned = draft_cleaned_flag
        if cleanup_draft:
            try:
                ddir = self.draft_dir(draft_id)
                if ddir.exists():
                    _safe_remove_tree(ddir, self.drafts_dir, require_prefix=DRAFT_PREFIX, exact_parent=self.drafts_dir)
                draft_cleaned = True
                if meta.get("index_state") == INDEX_SYNCED:
                    try:
                        self._meta_path(draft_id).unlink()
                    except OSError:
                        pass
                else:
                    meta["draft_cleaned"] = True
                    try:
                        self._write_meta(meta)
                    except Exception:
                        pass
            except Exception as exc:
                meta_write_warning = meta_write_warning or f"cleanup_failed: {exc}"
        status = "saved_index_pending" if pending else "saved"
        message = ("已保存，但最近记录索引写入失败，可重试索引（不会重复复制） / Saved; recent index pending retry (no recopy)"
                   if pending else "已保存 / Saved")
        details = {"staging_removed": True, "verified_copy": True, "volume": outcome.details.get("volume", {}),
                   "mode": outcome.mode, "summary": summary.to_dict(), "index_etag": index_etag if index else "",
                   "warnings": [w for w in [meta_write_warning] if w]}
        return SaveResult(ok=True, status=status, code="", message=message, draft_id=draft_id,
                          recording_id=recording_id, target_path=target, mode=outcome.mode,
                          frames=outcome.frames, incomplete=bool(outcome.incomplete),
                          bytes_copied=outcome.bytes_copied,
                          index_status=index_status, index_error=index_error, index_pending=pending,
                          conflict=False, retryable=False, draft_cleaned=draft_cleaned, details=details)

    def save_as(self, source: Any, parent: Any, name: Any, *, allow_incomplete: bool = False,
                index: bool = True, expected_etag: Optional[str] = None,
                cleanup_draft: bool = False, cross_volume: Optional[bool] = None,
                verify_crc: bool = True) -> SaveResult:
        """ZH: 另存为：从已保存草稿或正式记录目录复制到新位置，绝不覆盖原记录；草稿另存遵循显式保存规则。

        EN: Save-as: copy a saved draft or formal record to a new target without touching the original; draft save-as
        follows the explicit-save rules.
        """
        meta = self._try_resolve_draft(source)
        if meta is not None:
            did = str(meta["draft_id"])
            state = str(meta.get("state") or "")
            recording_id = str(meta.get("recording_id") or "")
            if state == STATE_SAVED:
                saved_path = str(meta.get("saved_path") or "")
                if not saved_path:
                    return SaveResult(ok=False, status="failed", code="saved_path_missing", message="已保存路径缺失 / Saved path missing", draft_id=did, recording_id=recording_id)
                return self._save_as_record(saved_path, parent, name, index=index, expected_etag=expected_etag,
                                            cross_volume=cross_volume, verify_crc=verify_crc, draft_meta=meta)
            allowed, code, msg = self._can_operate(meta)
            if not allowed:
                return SaveResult(ok=False, status="failed", code=code, message=msg, draft_id=did, recording_id=recording_id)
            if state in (STATE_DISCARDED, STATE_SAVING):
                return SaveResult(ok=False, status="failed", code="draft_not_ready", message="草稿不可另存 / Draft cannot be saved now", draft_id=did, recording_id=recording_id)
            if state == STATE_EMPTY:
                return SaveResult(ok=False, status="failed", code="zero_frames", message="未收到可录制的数据 / No frames captured", draft_id=did, recording_id=recording_id)
            if not self._in_progress_guard(did):
                return SaveResult(ok=False, status="failed", code="draft_busy", message="该草稿正在保存 / Draft save in progress", draft_id=did, recording_id=recording_id)
            try:
                w = self._bound_writer(did)
                report = self._evaluate_draft(meta, writer=w, verify_crc=verify_crc)
                prev_state = report.state
                if state == STATE_READY:
                    if not report.complete or not report.ok:
                        return self._save_failure(meta, status="failed", code="draft_verify_failed",
                                                  message="草稿完整性校验失败 / Draft integrity check failed",
                                                  prev_state=STATE_INTERRUPTED, draft_id=did, recording_id=recording_id)
                    source_kind, expect_incomplete = "ready", False
                elif state == STATE_INTERRUPTED or report.state == STATE_INTERRUPTED:
                    if not allow_incomplete:
                        return self._save_failure(meta, status="not_ready", code="draft_interrupted",
                                                  message="中断草稿需检查/恢复或显式允许不完整保存 / Interrupted draft requires recovery or allow_incomplete=True",
                                                  prev_state=STATE_INTERRUPTED, draft_id=did, recording_id=recording_id)
                    if not report.recoverable_prefix or report.prefix_frames <= 0:
                        return self._save_failure(meta, status="failed", code="no_recoverable_frames",
                                                  message="没有可恢复的完整帧 / No recoverable frames",
                                                  prev_state=STATE_INTERRUPTED, draft_id=did, recording_id=recording_id)
                    source_kind, expect_incomplete = "incomplete", True
                else:
                    return self._save_failure(meta, status="not_ready", code="draft_not_ready",
                                              message="草稿尚未整理完成 / Draft is not finalized",
                                              prev_state=str(meta.get("state") or ""), draft_id=did, recording_id=recording_id)
                tv = self.validate_target(parent, name)
                if not tv.ok:
                    return self._save_failure(meta, status=tv.status or "invalid_target", code=tv.code, message=tv.message,
                                              prev_state=prev_state, target=tv.target, suggested=tv.suggested_name,
                                              draft_id=did, recording_id=recording_id, details=tv.to_dict())
                now_ns = self._now_ns()
                old_meta = dict(meta)
                meta.update({"state": STATE_SAVING,
                             "last_publish": {"state": "saving", "target": tv.target, "operation": "save_as",
                                              "recording_id": recording_id, "started_utc": _iso_from_ns(now_ns),
                                              "incomplete": expect_incomplete},
                             "last_error": "", "updated_ns": now_ns, "updated_utc": _iso_from_ns(now_ns)})
                try:
                    self._write_meta(meta)
                except Exception as exc:
                    meta.clear(); meta.update(old_meta)
                    return self._save_failure(meta, status="failed", code="metadata_write_failed",
                                              message=f"无法写入草稿元数据 / Cannot write metadata: {exc}",
                                              prev_state=prev_state, target=tv.target, draft_id=did, recording_id=recording_id)
                outcome = self._publish_tree(source_dir=self.draft_dir(did), parent=parent, name=name, operation="save_as",
                                             recording_id=recording_id, source_kind=source_kind, report=report,
                                             draft_meta=meta, cross_volume=cross_volume, verify_crc=verify_crc,
                                             expected_frames=report.prefix_frames, expect_incomplete=expect_incomplete)
                if not outcome.ok:
                    return self._save_failure(meta, status=outcome.status, code=outcome.code, message=outcome.message,
                                              prev_state=prev_state, target=tv.target, suggested=outcome.suggested_name,
                                              details=outcome.details, draft_id=did, recording_id=recording_id)
                return self._finish_save_success(meta, outcome, operation="save_as", draft_id=did, recording_id=recording_id,
                                                 index=index, expected_etag=expected_etag, cleanup_draft=cleanup_draft,
                                                 draft_cleaned_flag=False, source_recording_id=recording_id)
            finally:
                self._release_save_guard(did)
        # formal record directory | ZH: 正式记录目录另存为
        record_dir = _abs_path(source) if isinstance(source, (str, os.PathLike)) else None
        if record_dir is None:
            return SaveResult(ok=False, status="failed", code="source_not_found", message="另存源不存在 / Save-as source not found")
        return self._save_as_record(record_dir, parent, name, index=index, expected_etag=expected_etag,
                                    cross_volume=cross_volume, verify_crc=verify_crc, draft_meta=None)

    def _save_as_record(self, source_dir: Path, parent: Any, name: Any, *, index: bool,
                        expected_etag: Optional[str], cross_volume: Optional[bool], verify_crc: bool,
                        draft_meta: Optional[Mapping[str, Any]]) -> SaveResult:
        src = _abs_path(source_dir)
        if _is_within(src, self.drafts_dir):
            return SaveResult(ok=False, status="failed", code="draft_not_formal", message="未保存草稿不能直接另存为正式记录 / Unsaved draft is not a formal record")
        summary = _inspect_record_dir(src)
        if not summary.valid:
            return SaveResult(ok=False, status="failed", code=summary.error_code or "invalid_record",
                              message=summary.error or "另存源不是有效记录 / Save-as source is not a valid record",
                              details={"summary": summary.to_dict()})
        tv = self.validate_target(parent, name)
        if not tv.ok:
            return SaveResult(ok=False, status=tv.status or "invalid_target", code=tv.code, message=tv.message,
                              suggested_name=tv.suggested_name, details=tv.to_dict())
        source_report = _analyse_directory(src, verify_crc=verify_crc)
        if source_report.prefix_frames <= 0:
            return SaveResult(ok=False, status="failed", code="invalid_record", message="另存源没有可读取的帧 / Source has no readable frames")
        expected_incomplete = bool(source_report.incomplete or summary.incomplete or not source_report.complete)
        new_recording_id = secrets.token_hex(8)
        source_recording_id = summary.recording_id or ""
        outcome = self._publish_tree(source_dir=src, parent=parent, name=name, operation="save_as",
                                     recording_id=new_recording_id, source_recording_id=source_recording_id,
                                     source_kind="record", report=source_report, draft_meta=draft_meta,
                                     cross_volume=cross_volume, verify_crc=verify_crc,
                                     expected_frames=source_report.prefix_frames, expect_incomplete=expected_incomplete)
        if not outcome.ok:
            return SaveResult(ok=False, status=outcome.status, code=outcome.code, message=outcome.message,
                              suggested_name=outcome.suggested_name, conflict=outcome.code == "name_conflict",
                              retryable=True, details=outcome.details)
        target_p = _abs_path(outcome.target)
        target_summary = _inspect_record_dir(target_p)
        index_status = "skipped"
        index_error = ""
        pending = False
        entry = self._build_entry(target_p, origin="save_as", summary=target_summary,
                                  extra={"draft_id": str(draft_meta.get("draft_id")) if draft_meta else "",
                                         "recording_id": new_recording_id,
                                         "incomplete": bool(outcome.incomplete), "mode": outcome.mode,
                                         "source_path": str(src), "source_recording_id": source_recording_id})
        if index:
            try:
                res = self._index_upsert_entries([entry], expected_etag=expected_etag)
            except Exception as exc:
                res = IndexWriteResult(ok=False, code="index_failed", message=str(exc))
            if res.ok:
                index_status = INDEX_SYNCED
                index_etag = res.etag
            else:
                index_status = INDEX_PENDING
                index_error = res.message or res.code
                pending = True
                index_etag = ""
                try:
                    self._write_pending_index(entry, target_p, origin="save_as")
                except Exception:
                    pass
        else:
            index_etag = ""
        status = "saved_index_pending" if pending else "saved"
        message = "已另存为；原记录未改动 / Saved as a new copy; original untouched"
        if pending:
            message += "；最近索引写入失败，可重试索引 / recent index pending retry"
        return SaveResult(ok=True, status=status, code="", message=message, draft_id="",
                          recording_id=new_recording_id, target_path=str(target_p), mode=outcome.mode,
                          frames=outcome.frames, incomplete=bool(outcome.incomplete),
                          bytes_copied=outcome.bytes_copied,
                          index_status=index_status, index_error=index_error, index_pending=pending,
                          conflict=False, retryable=False, details={"source_path": str(src),
                                                                     "source_recording_id": source_recording_id,
                                                                     "mode": outcome.mode, "index_etag": index_etag,
                                                                     "summary": target_summary.to_dict()})

    # ------------------------------------------------------------------ recent index
    @property
    def _index_lock_path(self) -> Path:
        return self.recent_index_path.with_name(self.recent_index_path.name + ".lock")

    @contextmanager
    def _index_guard(self):
        lock_path = self._index_lock_path
        try:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            fh = _acquire_lock_file(lock_path, timeout=15.0)
        except IndexWriteError:
            raise
        except Exception as exc:
            raise IndexWriteError("index_lock_failed", f"无法锁定最近索引 / Cannot lock recent index: {exc}") from exc
        try:
            yield
        finally:
            _release_lock_file(fh)

    def _read_index_snapshot_unlocked(self, *, strict: bool = True) -> IndexSnapshot:
        path = self.recent_index_path
        if not path.exists():
            return IndexSnapshot(path=str(path), exists=False, etag="", revision=0, updated_utc="", entries=[])
        if not path.is_file():
            err = IndexReadError("index_unreadable", f"最近索引不是文件 / Recent index is not a file: {path}")
            if strict:
                raise err
            return IndexSnapshot(path=str(path), exists=True, etag="", corrupt=True, error=str(err))
        try:
            raw = path.read_bytes()
        except OSError as exc:
            err = IndexReadError("index_unreadable", f"无法读取最近索引 / Cannot read recent index: {exc}")
            if strict:
                raise err
            return IndexSnapshot(path=str(path), exists=True, etag="", corrupt=True, error=str(err))
        etag = f"sha256:{_sha256_bytes(raw)}"
        try:
            doc = json.loads(raw.decode("utf-8"))
            if not isinstance(doc, dict) or doc.get("schema") != INDEX_SCHEMA or not isinstance(doc.get("entries"), list):
                raise ValueError("unexpected index schema")
            entries = [e for e in doc.get("entries") if isinstance(e, dict) and e.get("path")]
            return IndexSnapshot(path=str(path), exists=True, etag=etag,
                                 revision=int(doc.get("revision") or 0),
                                 updated_utc=str(doc.get("updated_utc") or ""),
                                 entries=entries)
        except Exception as exc:
            err = IndexReadError("index_corrupt", f"最近索引损坏 / Recent index corrupt: {exc}")
            if strict:
                raise err
            return IndexSnapshot(path=str(path), exists=True, etag=etag, corrupt=True, error=str(err))

    def read_recent_index(self, *, strict: bool = True) -> IndexSnapshot:
        "ZH: 读取最近索引快照（独立于磁盘扫描）；不写入。strict=False 时损坏索引返回 corrupt 快照。 EN: Read the recent-index snapshot (independent of disk scanning) without writing."
        if strict:
            return self._read_index_snapshot_unlocked(strict=True)
        try:
            return self._read_index_snapshot_unlocked(strict=False)
        except Exception as exc:
            return IndexSnapshot(path=str(self.recent_index_path), exists=self.recent_index_path.exists(), corrupt=True, error=str(exc))

    def _write_index_doc_unlocked(self, entries: list[dict], *, expected_etag: Optional[str],
                                  allow_corrupt: bool = False) -> IndexWriteResult:
        current: Optional[IndexSnapshot] = None
        current_etag = ""
        try:
            current = self._read_index_snapshot_unlocked(strict=True)
            current_etag = current.etag
        except IndexReadError as exc:
            path = self.recent_index_path
            if path.exists() and path.is_file():
                try:
                    current_etag = f"sha256:{_sha256_bytes(path.read_bytes())}"
                except OSError:
                    current_etag = ""
                if not allow_corrupt:
                    return IndexWriteResult(ok=False, code=exc.code, message=exc.message, current_etag=current_etag)
            else:
                current_etag = ""
                if not allow_corrupt:
                    return IndexWriteResult(ok=False, code=exc.code, message=exc.message)
        if expected_etag is not None and expected_etag != current_etag:
            return IndexWriteResult(ok=False, code="etag_conflict",
                                    message="最近索引已被其他操作更新，请重新加载 / Recent index changed; reload and retry",
                                    current_etag=current_etag, etag=current_etag,
                                    revision=current.revision if current else 0,
                                    entries=list(current.entries) if current else [])
        revision = (current.revision if current is not None else 0) + 1
        now_iso = _now_iso(self._now())
        entries = entries[: self.max_recent_entries]
        doc = {"schema": INDEX_SCHEMA, "revision": revision, "updated_utc": now_iso,
               "app": "ArrayReader", "entries": entries}
        text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
        data = text.encode("utf-8")
        try:
            _atomic_write_bytes(self.recent_index_path, data)
        except Exception as exc:
            return IndexWriteResult(ok=False, code="index_write_failed",
                                    message=f"最近索引写入失败 / Recent index write failed: {exc}",
                                    current_etag=current_etag, etag=current_etag,
                                    revision=(current.revision if current else 0),
                                    entries=list(current.entries) if current else [])
        etag = f"sha256:{_sha256_bytes(data)}"
        snap = IndexSnapshot(path=str(self.recent_index_path), exists=True, etag=etag, revision=revision,
                             updated_utc=now_iso, entries=entries)
        return IndexWriteResult(ok=True, etag=etag, revision=revision, entries=entries,
                                current_etag=current_etag, snapshot=snap)

    def _build_entry(self, path: os.PathLike | str, *, origin: str, summary: Optional[RecordSummary] = None,
                     extra: Optional[dict] = None) -> dict:
        p = _abs_path(path)
        s = summary or _inspect_record_dir(p)
        now_iso = _now_iso(self._now())
        entry = {
            "path": str(p),
            "name": p.name,
            "origin": origin,
            "added_utc": now_iso,
            "last_activity_utc": now_iso,
            "opened_utc": now_iso if origin == "opened" else "",
            "saved_utc": now_iso if origin in ("saved", "save_as") else "",
            "imported_utc": now_iso if origin == "imported" else "",
            "recording_id": s.recording_id,
            "draft_id": s.draft_id,
            "incomplete": bool(s.incomplete),
            "schema": s.schema,
            "status": s.status,
            "frames": int(s.frames),
            "rows": int(s.rows),
            "cols": int(s.cols),
            "duration_s": float(s.duration_s),
            "temps": int(s.temps),
            "size_bytes": int(s.size_bytes),
            "source": s.source,
            "board": dict(s.board),
            "session": dict(s.session),
            "created_utc": s.created_utc,
            "ended_utc": s.ended_utc,
            "end_reason": s.end_reason,
        }
        if extra:
            for k, v in extra.items():
                if v not in (None, ""):
                    entry[k] = v
        return entry

    @staticmethod
    def _merge_entries(existing: list[dict], new_entries: list[dict]) -> list[dict]:
        """ZH: 新条目置顶并覆盖非空元数据；保留首次加入时间、已有 opened/saved/imported 时间与缺失的来源字段。

        EN: New entries go first and overwrite non-empty metadata; first-added time and existing provenance timestamps stay.
        """
        old_by_key: dict[str, dict] = {}
        old_order: list[str] = []
        for entry in existing or []:
            path = entry.get("path")
            if not path:
                continue
            key = _same_path_key(path)
            if key not in old_by_key:
                old_by_key[key] = dict(entry)
                old_order.append(key)
        new_by_key: dict[str, dict] = {}
        new_order: list[str] = []
        for entry in new_entries or []:
            path = entry.get("path")
            if not path:
                continue
            key = _same_path_key(path)
            if key in new_by_key:
                cur = new_by_key[key]
                for field_name, val in entry.items():
                    if field_name == "added_utc":
                        continue
                    if val not in (None, "", {}, []):
                        cur[field_name] = val
                continue
            old = old_by_key.get(key, {})
            cur = dict(old)
            for field_name, val in entry.items():
                if field_name == "added_utc":
                    continue
                if val in (None, "", {}, []):
                    cur.setdefault(field_name, val)
                else:
                    cur[field_name] = val
            cur["added_utc"] = old.get("added_utc") or entry.get("added_utc") or _now_iso()
            if not cur.get("last_activity_utc"):
                cur["last_activity_utc"] = entry.get("last_activity_utc") or cur["added_utc"]
            if not cur.get("recording_id") and old.get("recording_id"):
                cur["recording_id"] = old["recording_id"]
            new_by_key[key] = cur
            new_order.append(key)
        merged = [new_by_key[k] for k in new_order]
        for key in old_order:
            if key not in new_by_key:
                merged.append(old_by_key[key])
        return merged
    def _index_upsert_entries(self, entries: list[dict], *, expected_etag: Optional[str] = None) -> IndexWriteResult:
        # preserve caller-provided added/opened/saved timestamps on fresh entries; merge with existing
        for e in entries:
            e.setdefault("added_utc", _now_iso(self._now()))
            e.setdefault("last_activity_utc", e["added_utc"])
        try:
            with self._index_guard():
                try:
                    cur = self._read_index_snapshot_unlocked(strict=True)
                except IndexReadError as exc:
                    return IndexWriteResult(ok=False, code=exc.code, message=exc.message)
                if expected_etag is not None and expected_etag != cur.etag:
                    return IndexWriteResult(ok=False, code="etag_conflict",
                                            message="最近索引已被其他操作更新，请重新加载 / Recent index changed; reload and retry",
                                            current_etag=cur.etag, etag=cur.etag, revision=cur.revision, entries=list(cur.entries))
                merged = self._merge_entries(cur.entries, entries)
                return self._write_index_doc_unlocked(merged, expected_etag=None)
        except IndexWriteError as exc:
            return IndexWriteResult(ok=False, code=exc.code, message=exc.message)
        except Exception as exc:
            return IndexWriteResult(ok=False, code="index_failed", message=str(exc))

    def add_recent(self, path: os.PathLike | str, *, origin: str = "opened",
                   expected_etag: Optional[str] = None) -> IndexWriteResult:
        "ZH: 显式打开/主动加入一条有效正式记录到最近索引；仅当用户主动调用，不自动扫描磁盘。 EN: Explicitly add one valid formal record to the recent index; never triggered by disk scanning."
        if not isinstance(path, (str, os.PathLike)):
            return IndexWriteResult(ok=False, code="invalid_path", message="路径无效 / Invalid path")
        p = _abs_path(path)
        if _is_within(p, self.drafts_dir):
            return IndexWriteResult(ok=False, code="draft_not_formal", message="未保存草稿不进入最近记录 / Unsaved draft is not a recent record")
        summary = _inspect_record_dir(p)
        if not summary.valid:
            return IndexWriteResult(ok=False, code=summary.error_code or "invalid_record",
                                    message=summary.error or "不是有效记录 / Not a valid record")
        entry = self._build_entry(p, origin=origin, summary=summary)
        return self._index_upsert_entries([entry], expected_etag=expected_etag)

    def remove_recent(self, path: os.PathLike | str, *, expected_etag: Optional[str] = None) -> IndexWriteResult:
        "ZH: 仅从最近索引移除一项，不删除磁盘文件。 EN: Remove one index entry only; never delete files."
        target_key = _same_path_key(path)
        try:
            with self._index_guard():
                try:
                    cur = self._read_index_snapshot_unlocked(strict=True)
                except IndexReadError as exc:
                    return IndexWriteResult(ok=False, code=exc.code, message=exc.message)
                if expected_etag is not None and expected_etag != cur.etag:
                    return IndexWriteResult(ok=False, code="etag_conflict",
                                            message="最近索引已被其他操作更新 / Recent index changed",
                                            current_etag=cur.etag, etag=cur.etag, revision=cur.revision, entries=list(cur.entries))
                remaining = [e for e in cur.entries if _same_path_key(e.get("path", "")) != target_key]
                if len(remaining) == len(cur.entries):
                    return IndexWriteResult(ok=True, code="not_found", etag=cur.etag, revision=cur.revision,
                                            entries=list(cur.entries), current_etag=cur.etag, snapshot=cur)
                return self._write_index_doc_unlocked(remaining, expected_etag=None)
        except IndexWriteError as exc:
            return IndexWriteResult(ok=False, code=exc.code, message=exc.message)
        except Exception as exc:
            return IndexWriteResult(ok=False, code="index_failed", message=str(exc))

    def clear_recent(self, *, expected_etag: Optional[str] = None) -> IndexWriteResult:
        "ZH: 清空最近索引（仅索引，不删除任何记录文件）；可清空损坏索引。 EN: Clear the recent index only (never deletes record files); corrupt indexes can be cleared."
        try:
            with self._index_guard():
                return self._write_index_doc_unlocked([], expected_etag=expected_etag, allow_corrupt=True)
        except IndexWriteError as exc:
            return IndexWriteResult(ok=False, code=exc.code, message=exc.message)
        except Exception as exc:
            return IndexWriteResult(ok=False, code="index_failed", message=str(exc))

    # ------------------------------------------------------------------ index retry
    def _write_pending_index(self, entry: dict, target: Path, *, origin: str) -> Path:
        self._ensure_workspace()
        rid = str(entry.get("recording_id") or secrets.token_hex(8))
        p = self.pending_index_dir / f"{rid}.json"
        self.pending_index_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(p, {"schema": SCHEMA, "recording_id": rid, "target": str(target),
                               "origin": origin, "entry": entry, "created_utc": _now_iso(self._now())}, fsync=False)
        return p

    def _add_saved_target_index(self, meta: Mapping[str, Any], target: str, *,
                                expected_etag: Optional[str] = None) -> tuple[bool, str]:
        target_p = _abs_path(target)
        s = _inspect_record_dir(target_p)
        if not s.valid:
            return False, s.error or "saved target is not a valid record"
        origin = "save_as" if str((meta.get("last_publish") or {}).get("operation")) == "save_as" else "saved"
        entry = self._build_entry(target_p, origin=origin, summary=s,
                                  extra={"draft_id": str(meta.get("draft_id") or ""),
                                         "recording_id": str(meta.get("recording_id") or ""),
                                         "incomplete": bool(meta.get("incomplete")),
                                         "recovered_from": str(meta.get("recovered_from") or "")})
        res = self._index_upsert_entries([entry], expected_etag=expected_etag)
        if res.ok:
            return True, ""
        return False, res.message or res.code

    def retry_recent_index(self, draft_id: Optional[str] = None, *,
                           expected_etag: Optional[str] = None) -> RetryResult:
        """ZH: 重试保存成功后未写入的最近索引：只读写索引，绝不复制/移动记录文件。也处理另存为留下的待重试条目。

        EN: Retry recent-index writes after a successful save without copying or moving any record file. Also
        processes pending save-as entries.
        """
        out = RetryResult(ok=True)
        targets: list[tuple[str, dict, str, str]] = []  # (key, meta, target, kind)
        if draft_id is not None:
            try:
                meta = self._load_meta(draft_id)
            except Exception as exc:
                return RetryResult(ok=False, code="draft_not_found", message=str(exc))
            allowed, code, msg = self._can_operate(meta)
            if not allowed:
                return RetryResult(ok=False, code=code, message=msg, pending=[str(draft_id)])
            if meta.get("state") != STATE_SAVED:
                return RetryResult(ok=False, code="not_saved", message="草稿尚未保存，无需补索引 / Draft is not saved", pending=[str(draft_id)])
            if meta.get("index_state") == INDEX_SYNCED:
                return RetryResult(ok=True, code="already_synced", message="最近索引已同步 / Recent index already synced")
            targets.append((str(draft_id), meta, str(meta.get("saved_path") or ""), "draft"))
        else:
            if self.meta_dir.exists():
                for mp in sorted(self.meta_dir.glob("*.json"), key=lambda p: p.name):
                    try:
                        meta = self._load_meta(mp.stem)
                    except Exception:
                        continue
                    if meta.get("state") == STATE_SAVED and meta.get("index_state") == INDEX_PENDING:
                        allowed, _code, _msg = self._can_operate(meta)
                        if not allowed:
                            continue
                        targets.append((mp.stem, meta, str(meta.get("saved_path") or ""), "draft"))
            if self.pending_index_dir.exists():
                for pp in sorted(self.pending_index_dir.glob("*.json"), key=lambda p: p.name):
                    try:
                        doc = _read_json_file(pp)
                    except Exception:
                        continue
                    if isinstance(doc, dict) and isinstance(doc.get("entry"), dict):
                        targets.append((str(doc.get("recording_id") or pp.stem), doc, str(doc.get("target") or ""), "ledger"))
        for key, meta, target, kind in targets:
            target_p = _abs_path(target) if target else None
            if target_p is None or not target_p.exists():
                out.ok = False
                out.code = "saved_target_missing"
                out.index_error = "saved target missing"
                out.pending.append(key)
                out.results.append({"id": key, "ok": False, "code": "saved_target_missing", "target": target})
                continue
            if kind == "draft":
                rec_id = str(meta.get("recording_id") or "")
                lp = meta.get("last_publish") or {}
                if _provenance_matches(target_p, str(lp.get("recording_id") or rec_id)) is False:
                    # target may be an externally preserved old copy without provenance; allow if store.json missing, reject mismatch
                    prov = target_p / PROVENANCE_NAME
                    if _file_regular(prov):
                        try:
                            pd = _read_json_file(prov)
                        except Exception:
                            pd = {}
                        if isinstance(pd, dict) and str(pd.get("recording_id") or "") and str(pd.get("recording_id")) != rec_id:
                            out.ok = False
                            out.code = "provenance_mismatch"
                            out.pending.append(key)
                            out.results.append({"id": key, "ok": False, "code": "provenance_mismatch", "target": target})
                            continue
                ok, err = self._add_saved_target_index(meta, str(target_p), expected_etag=expected_etag)
                if ok:
                    meta["index_state"] = INDEX_SYNCED
                    meta["index_error"] = ""
                    try:
                        self._write_meta(meta)
                    except Exception as exc:
                        err = f"metadata write failed: {exc}"
                        ok = False
                    if meta.get("draft_cleaned") and meta.get("index_state") == INDEX_SYNCED:
                        try:
                            self._meta_path(str(meta.get("draft_id"))).unlink()
                        except OSError:
                            pass
                if ok:
                    out.synced.append(key)
                    out.results.append({"id": key, "ok": True, "target": target})
                    snap = self.read_recent_index(strict=False)
                    out.etag = snap.etag
                else:
                    out.ok = False
                    out.pending.append(key)
                    out.index_error = err
                    out.code = "index_failed"
                    out.results.append({"id": key, "ok": False, "code": "index_failed", "message": err, "target": target})
            else:
                entry = dict(meta.get("entry") or {})
                entry["path"] = str(target_p)
                entry.setdefault("added_utc", _now_iso(self._now()))
                entry.setdefault("last_activity_utc", entry["added_utc"])
                try:
                    res = self._index_upsert_entries([entry], expected_etag=expected_etag)
                except Exception as exc:
                    res = IndexWriteResult(ok=False, code="index_failed", message=str(exc))
                if res.ok:
                    try:
                        (self.pending_index_dir / f"{key}.json").unlink()
                    except OSError:
                        pass
                    out.synced.append(key)
                    out.results.append({"id": key, "ok": True, "target": target})
                    out.etag = res.etag
                else:
                    out.ok = False
                    out.pending.append(key)
                    out.index_error = res.message or res.code
                    out.code = "index_failed"
                    out.results.append({"id": key, "ok": False, "code": res.code, "message": res.message, "target": target})
        if out.ok and not out.synced and out.code == "":
            out.code = "nothing_to_retry"
        return out

    # ------------------------------------------------------------------ open / history import
    def open_record(self, path: os.PathLike | str, *, add_to_recent: bool = True,
                    expected_etag: Optional[str] = None) -> OpenResult:
        """ZH: 主动打开已有记录（只读，不改动源目录内容）；有效正式记录默认加入最近索引。

        EN: Actively open an existing record (read-only; never writes the source directory); valid formal records
        are added to the recent index by default.
        """
        p = _abs_path(path)
        if _is_within(p, self.drafts_dir):
            return OpenResult(ok=False, code="draft_not_formal", message="草稿不是正式记录，不能用打开记录入口 / Draft is not a formal record")
        summary = _inspect_record_dir(p)
        if not summary.valid:
            return OpenResult(ok=False, code=summary.error_code or "invalid_record",
                              message=summary.error or "不是有效记录 / Not a valid record", path=str(p), summary=summary.to_dict())
        out = OpenResult(ok=True, path=str(p), summary=summary.to_dict(), read_only=True)
        if add_to_recent:
            res = self.add_recent(p, origin="opened", expected_etag=expected_etag)
            if res.ok:
                out.added_to_recent = True
                out.index_status = INDEX_SYNCED
            else:
                out.added_to_recent = False
                out.index_status = INDEX_PENDING
                out.index_pending = True
                out.index_error = res.message or res.code
                out.message = "记录可只读打开，但最近索引写入失败 / Record opened read-only; recent index write failed"
        return out

    def discover_history(self, root: os.PathLike | str, *, include_root: bool = True) -> HistoryScan:
        """ZH: 只读列出用户明确选择的旧目录中的历史记录候选；不加入最近、不修改/搬移/删除任何旧文件。

        EN: Read-only listing of legacy record candidates under a user-chosen directory; never imports, edits,
        moves or deletes anything.
        """
        r = _abs_path(root)
        scan = HistoryScan(root=str(r), generated_utc=_now_iso(self._now()))
        if not r.exists():
            scan.errors.append("历史目录不存在 / History directory not found")
            return scan
        if not r.is_dir():
            scan.errors.append("历史路径不是目录 / History path is not a directory")
            return scan
        candidates: list[Path] = []
        if include_root and (r / "manifest.json").is_file():
            candidates.append(r)
        try:
            with os.scandir(r) as it:
                for entry in sorted(it, key=lambda e: e.name):
                    try:
                        if entry.is_dir(follow_symlinks=False) and (Path(entry.path) / "manifest.json").is_file():
                            candidates.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError as exc:
            scan.errors.append(f"无法读取历史目录 / Cannot read history directory: {exc}")
            return scan
        seen: set[str] = set()
        for cand in candidates:
            key = _same_path_key(cand)
            if key in seen:
                continue
            seen.add(key)
            s = _inspect_record_dir(cand)
            valid = s.valid
            err_code, err = s.error_code, s.error
            if _is_within(cand, self.drafts_dir):
                valid = False
                err_code = "draft_not_formal"
                err = "草稿工作区目录不是历史正式记录 / Draft workspace dir is not a legacy formal record"
            scan.candidates.append(HistoryCandidate(
                path=str(_abs_path(cand)), name=cand.name, valid=valid, schema=s.schema, status=s.status,
                incomplete=s.incomplete, frames=s.frames, rows=s.rows, cols=s.cols, duration_s=s.duration_s,
                size_bytes=s.size_bytes, source=s.source, board=dict(s.board), session=dict(s.session),
                created_utc=s.created_utc, ended_utc=s.ended_utc, error_code=err_code if not valid else "",
                error=err if not valid else "",
            ))
        return scan

    def import_history(self, paths: Iterable[os.PathLike | str], *,
                       expected_etag: Optional[str] = None) -> ImportResult:
        """ZH: 仅导入调用者明确勾选的旧记录路径；只读源目录，绝不自动导入或改写旧内容。 EN: Import only explicitly selected legacy paths; source dirs stay untouched."""
        paths_list = [p for p in (paths or [])]
        if not paths_list:
            return ImportResult(ok=True, code="nothing_selected", message="未选择任何历史记录 / No history records selected", index_status="skipped")
        entries: list[dict] = []
        imported: list[str] = []
        skipped: list[dict] = []
        for raw in paths_list:
            p = _abs_path(raw)
            if _is_within(p, self.drafts_dir):
                skipped.append({"path": str(p), "code": "draft_not_formal", "message": "草稿不是历史正式记录 / Draft is not a legacy formal record"})
                continue
            s = _inspect_record_dir(p)
            if not s.valid:
                skipped.append({"path": str(p), "code": s.error_code or "invalid_record", "message": s.error or "不是有效记录 / Not a valid record"})
                continue
            entries.append(self._build_entry(p, origin="imported", summary=s))
            imported.append(str(p))
        if not entries:
            return ImportResult(ok=False, code="no_valid_records", message="所选路径没有有效记录 / None of the selected paths is a valid record",
                                imported=[], skipped=skipped, index_status="skipped")
        res = self._index_upsert_entries(entries, expected_etag=expected_etag)
        if not res.ok:
            return ImportResult(ok=False, code=res.code or "index_failed", message=res.message or "最近索引写入失败 / Recent index write failed",
                                imported=[], skipped=skipped, etag=res.current_etag, index_status=INDEX_PENDING,
                                index_error=res.message or res.code)
        return ImportResult(ok=True, code="", message=f"已导入 {len(imported)} 项历史记录（源目录未改动） / Imported {len(imported)} legacy records; sources untouched",
                            imported=imported, skipped=skipped, entries=res.entries, etag=res.etag, index_status=INDEX_SYNCED)


# Internal publish outcome | ZH: 发布内部结果
@dataclass
class _PublishOutcome:
    ok: bool
    status: str = ""
    code: str = ""
    message: str = ""
    target: str = ""
    suggested_name: str = ""
    mode: str = ""
    bytes_copied: int = 0
    frames: int = 0
    incomplete: bool = False
    details: dict = field(default_factory=dict)


__all__ = [
    "SCHEMA", "INDEX_SCHEMA", "DRAFT_PREFIX", "STATE_RECORDING", "STATE_ORGANIZING",
    "STATE_READY", "STATE_SAVING", "STATE_SAVED", "STATE_INTERRUPTED", "STATE_EMPTY",
    "STATE_DISCARDED", "ACTIVE_STATES", "INDEX_SYNCED", "INDEX_PENDING",
    "StoreHooks", "DraftInfo", "VerificationReport", "FinalizeResult", "SaveResult",
    "TargetValidation", "OpenResult", "HistoryCandidate", "HistoryScan", "IndexSnapshot",
    "IndexWriteResult", "ImportResult", "DiscardPreview", "DiscardResult", "RecoveryResult",
    "RecoverResult", "CleanupResult", "RetryResult", "RecordSummary",
    "RecordingStoreError", "DraftNotFoundError", "IndexReadError", "IndexWriteError",
    "StoreSafetyError", "RecordingStore", "default_data_root", "default_workspace_root",
    "default_recent_index_path", "suggest_recording_name",
]
