"""ZH: 工作台 08 CSV 导出向导（独立 QDialog 组件，由主窗口按需打开，不占常驻空间）。

功能：来源摘要与选择（正式记录/最近记录/已整理草稿/中断草稿确认/冻结当前帧快照）、内容与测点、
范围与抽取、字段、分卷策略、目标位置/体积估算/预览、后台导出进度/取消/完成结果与打开所在文件夹。
所有遍历/估算/导出在后台线程运行；界面只轮询线程安全快照。导出不发布草稿、不更新最近记录、
不修改源记录或播放位置、不发送任何设备命令。

集成：主 Agent 用 open_csv_export_dialog(self, prefill=...) 打开；设置键为 csv/default_dir、
csv/remember_dir、csv/last_dir；详见交付目录 LEAD_INTEGRATION.md。

EN: Workbench 08 CSV export wizard (standalone QDialog component opened on demand; not resident in the
main window).

Source summary/selection (formal/recent records, organized drafts, interrupted draft with acknowledgement,
frozen current-frame snapshot), content/points, range/extraction, fields, chunk policy, target/estimate/
preview, background export progress/cancel/result/open-folder. All scanning/estimation/export runs on a
worker thread; the UI only polls a thread-safe snapshot. Exporting never publishes a draft, never updates
Recent, never changes the source or playback position and sends no device commands.

Integration: the lead opens it with open_csv_export_dialog(self, prefill=...); settings keys are
csv/default_dir, csv/remember_dir and csv/last_dir; see LEAD_INTEGRATION.md in the evidence folder."""
from __future__ import annotations

import json
import threading
import time
import weakref
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QSpinBox, QVBoxLayout, QWidget)

from .. import csv_export as CX
from ..i18n import tr as _tr
from .. import i18n as _i18n

SETTINGS_DEFAULT_DIR = "csv/default_dir"
SETTINGS_REMEMBER = "csv/remember_dir"
SETTINGS_LAST_DIR = "csv/last_dir"
DOCUMENTS_HOOK_ENV = "AR_CSV_DOCUMENTS_DIR"

_ACTIVE_DIALOGS: "weakref.WeakSet[CsvExportDialog]" = weakref.WeakSet()


# ---------------------------------------------------------------------------
# Small helpers | ZH: 小工具
# ---------------------------------------------------------------------------
def _fmt_bytes(value) -> str:
    "ZH: 十进制字节文本（B/KB/MB/GB）。 EN: Decimal byte text (B/KB/MB/GB)."
    try:
        n = float(value or 0)
    except (TypeError, ValueError):
        n = 0.0
    if n < 1000:
        return f"{int(n)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        n /= 1000.0
        if n < 1000.0 or unit == "TB":
            return f"{n:.2f} {unit}"
    return f"{n:.2f} TB"


def _fmt_seconds(value) -> str:
    if value is None:
        return "—"
    try:
        s = float(value)
    except (TypeError, ValueError):
        return "—"
    if s < 60:
        return f"{s:.2f} s"
    m, sec = divmod(s, 60.0)
    if m < 60:
        return f"{int(m)}m {sec:04.1f}s"
    h, m = divmod(m, 60.0)
    return f"{int(h)}h {int(m):02d}m {int(sec):02d}s"


def _truthy(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _settings_get(settings, key: str, default=""):
    if settings is None:
        return default
    try:
        val = settings.value(key, default)
        return default if val is None else val
    except Exception:
        return default


def _settings_set(settings, key: str, value) -> bool:
    if settings is None:
        return False
    try:
        settings.setValue(key, value)
        settings.sync()
        return True
    except Exception:
        return False


def default_documents_dir(hooks: Optional[CX.ExportHooks] = None) -> str:
    "ZH: 建议的默认目录：钩子/环境变量（测试隔离）→ 系统文档目录 → ~/Documents（仅建议，不自动写入）。 EN: Suggested default folder: hook/env (test isolation) -> system Documents -> ~/Documents (suggestion only, never writes)."
    if hooks is not None and hooks.documents_dir is not None:
        try:
            value = hooks.documents_dir()
            if value:
                return str(value)
        except Exception:
            pass
    try:
        import os
        env = os.environ.get(DOCUMENTS_HOOK_ENV, "")
        if env:
            return env
    except Exception:
        pass
    try:
        loc = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        if loc:
            return str(loc)
    except Exception:
        pass
    return str(Path.home() / "Documents")


def resolve_start_dir(settings, hooks: Optional[CX.ExportHooks] = None) -> tuple:
    """ZH: 起始目录优先级：记住的上次成功位置（开启记住且目录仍存在）→ 首选项 CSV 默认目录 → 系统文档目录。
    失效位置不静默回退到主目录写入，而是显示建议并让用户重新选择。
    EN: Start folder priority: remembered last successful folder (if enabled and still exists) -> Preferences CSV
    default folder -> system Documents. Invalid folders are explained, never silently written to home."""
    remember = _truthy(_settings_get(settings, SETTINGS_REMEMBER, "0"))
    last = str(_settings_get(settings, SETTINGS_LAST_DIR, "") or "").strip()
    default = str(_settings_get(settings, SETTINGS_DEFAULT_DIR, "") or "").strip()
    if remember and last and Path(last).is_dir():
        return last, "last"
    if default and Path(default).is_dir():
        return default, "default"
    docs = default_documents_dir(hooks)
    return docs, "documents"


def _host_settings(host) -> Optional[QSettings]:
    s = getattr(host, "settings", None)
    return s if s is not None else None


def _host_store(host):
    return getattr(host, "recording_store", None)


def _host_hooks(host) -> CX.ExportHooks:
    h = getattr(host, "csv_export_hooks", None)
    if isinstance(h, CX.ExportHooks):
        return h
    if isinstance(h, dict):
        try:
            return CX.ExportHooks(**h)
        except Exception:
            return CX.ExportHooks()
    return CX.ExportHooks()


def _host_current_board(host):
    fn = getattr(host, "_current_board", None)
    if callable(fn):
        try:
            return fn()
        except Exception:
            return None
    return getattr(host, "current_board", None)


def _kind_label(kind: str) -> str:
    key = {"formal_record": "ui.csv.kind.formal", "record": "ui.csv.kind.formal", "recent": "ui.csv.kind.recent",
           "draft": "ui.csv.kind.draft", "current_frame": "ui.csv.kind.current_frame",
           "synthetic": "ui.csv.kind.synthetic"}.get(str(kind), "ui.csv.kind.formal")
    return _tr(key)


def _board_text(board: dict, *, with_uid: bool = True) -> str:
    b = dict(board or {})
    name = str(b.get("alias") or b.get("label") or b.get("name") or "").strip()
    bid = str(b.get("board_id") or b.get("model_label") or "").strip()
    uid = str(b.get("uid_hex") or "")[-4:]
    parts = []
    if name:
        parts.append(name)
    if bid and bid not in parts:
        parts.append(bid)
    if not parts:
        parts.append(_tr("ui.csv.source.no_board"))
    text = " / ".join(parts)
    if with_uid and uid:
        text += f" #{uid}"
    return text


def _source_kind_text(info: dict) -> str:
    return _kind_label(info.get("kind", "formal_record"))


def _sim_text(info: dict) -> str:
    return _tr("ui.csv.source.sim") if info.get("sim") else _tr("ui.csv.source.real")


def _source_quick_info(src) -> dict:
    "ZH: 快速摘要（不扫描索引）。 EN: Quick summary (no index scan)."
    try:
        return src.summary()
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Source descriptors & discovery | ZH: 来源描述与发现
# ---------------------------------------------------------------------------
@dataclass
class SourceChoice:
    "ZH: 一个可选导出源；available=False 时给出原因（如录制中/草稿处置中/没有完整当前帧）。 EN: One selectable export source; available=False carries the reason (recording in progress, draft being disposed, no complete current frame...)."

    key: str
    kind: str = "formal_record"
    label: str = ""
    path: str = ""
    draft_id: str = ""
    interrupted: bool = False
    available: bool = True
    reason: str = ""
    source: Any = None
    quick: dict = field(default_factory=dict)
    is_live: bool = False

    def display(self) -> str:
        text = self.label or self.key
        if not self.available and self.reason:
            text += " — " + self.reason
        return text


def _host_mapping_snapshot(host, b=None):
    "ZH: 从宿主/引擎/板卡收集传感器上下文或映射快照（可调用或字典；不存在返回 None）。 EN: Collect a sensor-context or mapping snapshot from host/engine/board (callable or dict; None if absent)."
    owners = [(host, ("csv_export_sensor_context", "csv_export_mapping")),
              (getattr(host, "engine", None), ("export_sensor_context", "sensor_context", "mapping_snapshot", "mapping", "wiring_active"))]
    for owner, names in owners:
        if owner is None:
            continue
        for name in names:
            try:
                v = getattr(owner, name, None)
            except Exception:
                continue
            if v is None:
                continue
            try:
                if callable(v):
                    try:
                        v = v(getattr(b, "key", "")) if b is not None else v()
                    except TypeError:
                        v = v()
                if hasattr(v, "to_dict"):
                    v = v.to_dict()
            except Exception:
                continue
            if isinstance(v, dict) and v:
                return v
    if b is not None:
        for name in ("wiring_active", "sensor_context", "export_mapping", "mapping_snapshot", "mapping", "wiring"):
            try:
                v = getattr(b, name, None)
            except Exception:
                continue
            if v is None:
                continue
            if hasattr(v, "to_dict"):
                try:
                    v = v.to_dict()
                except Exception:
                    continue
            if isinstance(v, dict) and v:
                return v
    return None


def capture_current_frame(host, hooks: Optional[CX.ExportHooks] = None):
    """ZH: 冻结当前完整帧副本（codes 深拷贝 + 板/会话/标定快照）；无完整帧返回 None。 EN: Freeze a copy of the current complete frame (codes copy + board/session/calibration snapshot); None when no complete frame exists."""
    b = _host_current_board(host)
    if b is None:
        return None, None
    codes = getattr(b, "latest_codes", None)
    rows = int(getattr(b, "rows", 0) or 0)
    cols = int(getattr(b, "cols", 0) or 0)
    if codes is None or rows <= 0 or cols <= 0:
        return None, b
    try:
        arr = codes.copy() if hasattr(codes, "copy") else list(codes)
    except Exception:
        return None, b
    engine = getattr(host, "engine", None)
    cal = None
    try:
        raw = (engine.calibrations.get(b.key) if engine is not None else None)
        if isinstance(raw, dict):
            cal = json.loads(json.dumps(raw, ensure_ascii=False, default=str))
    except Exception:
        cal = None
    sess = getattr(b, "session", None)
    session = {}
    direction = "FWD"
    try:
        if sess is not None:
            direction = "REV" if int(getattr(sess, "direction", 1)) == 2 else "FWD"
            session = {"sid": getattr(sess, "sid", 0), "boot": getattr(sess, "boot", 0), "mode": getattr(sess, "mode", 0),
                       "single": bool(getattr(sess, "single", False)), "mhz_req": getattr(sess, "mhz_req", 0),
                       "mhz_ack": getattr(sess, "mhz_ack", 0), "direction": direction,
                       "direction_code": getattr(sess, "direction", 1), "owner_port": getattr(sess, "owner_port", ""),
                       "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(getattr(sess, "started_wall", time.time())))}
    except Exception:
        session = {}
    model = getattr(b, "model", None)
    board = {"key": getattr(b, "key", ""), "model": model, "uid_hex": getattr(b, "uid_hex", ""),
             "alias": getattr(b, "alias", "") or "", "source": getattr(b, "source", "") or "",
             "board_id": "L1" if model == 1 else ("SIM" if model == 0xFF01 else ""),
             "app_version": getattr(getattr(b, "info", None), "app_version", None),
             "hw_revision": getattr(getattr(b, "info", None), "hw_revision", None)}
    frames_total = int(getattr(b, "frames_in_session", 0) or getattr(sess, "frames", 0) or 0)
    frame_index = max(0, frames_total - 1) if frames_total > 0 else 0
    latest_host = float(getattr(b, "latest_host", 0.0) or 0.0)
    latest_wall = float(getattr(b, "latest_wall", 0.0) or 0.0)
    recv_mono_ns = int(latest_host * 1e9) if latest_host > 0 else time.monotonic_ns()
    recv_unix_ns = int(latest_wall * 1e9) if latest_wall > 0 else time.time_ns()
    name = str(getattr(b, "alias", "") or board.get("board_id") or "current_frame")
    src = CX.make_current_frame_source(
        arr, rows=rows, cols=cols, seq=int(getattr(b, "latest_seq", 0) or 0),
        device_us=int(getattr(b, "latest_us", 0) or 0), recv_mono_ns=recv_mono_ns, recv_unix_ns=recv_unix_ns,
        frame_index=frame_index, direction=direction, board=board, session=session, calibration=cal,
        name=name, captured_utc=CX.format_iso_utc_ns(recv_unix_ns), source_kind_label="current_frame")
    try:
        snap = _host_mapping_snapshot(host, b)
        if snap is not None:
            src.export_mapping = snap
    except Exception:
        pass
    return src, b


def _quick_record_info(path: str) -> dict:
    "ZH: 轻量读取记录清单摘要（不读索引/帧）。 EN: Lightweight manifest summary (no index/frames read)."
    p = Path(path)
    mp = p / "manifest.json"
    try:
        man = json.loads(mp.read_text(encoding="utf-8"))
    except Exception:
        return {}
    info = CX._pick_info(man)
    board = man.get("board") or {}
    sess = man.get("session") or {}
    return {"name": p.name, "sim": CX._sim_flag(board, sess, man), "board": board, "session": sess,
            "rows": int(info.get("rows") or 0), "cols": int(info.get("cols") or 0),
            "direction": CX._direction_of(sess, board), "frames": int((man.get("counts") or {}).get("frames") or 0),
            "status": str(man.get("status") or ""), "incomplete": str(man.get("status") or "") == "incomplete",
            "created_utc": man.get("created_utc"), "ended_utc": man.get("ended_utc"),
            "calibration": man.get("calibration")}


def discover_sources(host, *, hooks: Optional[CX.ExportHooks] = None, extra_sources=None) -> list:
    """ZH: 发现可选来源：已打开/回放记录 → 最近正式记录 → 待保存/中断草稿 → 录制中草稿（不可用并说明）→ 冻结当前帧 → 宿主附加来源。
    EN: Discover sources: opened/replay record -> recent formal records -> ready/interrupted drafts -> active recording drafts (unavailable with reason) -> frozen current frame -> host extra sources."""
    out: list = []
    hooks = hooks or _host_hooks(host)
    store = _host_store(host)
    seen_paths = set()
    # 1) opened / replay record | ZH: 已打开/回放记录
    rec = getattr(host, "recording", None)
    if rec is not None:
        try:
            path = str(getattr(rec, "path", "") or "")
            p = Path(path)
            quick = _quick_record_info(path)
            if not quick:
                man = getattr(rec, "manifest", {}) or {}
                info = CX._pick_info(man)
                board = man.get("board") or {}
                sess = man.get("session") or {}
                quick = {"name": p.name, "sim": CX._sim_flag(board, sess, man), "board": board, "session": sess,
                         "rows": int(info.get("rows") or getattr(rec, "rows", 0) or 0),
                         "cols": int(info.get("cols") or getattr(rec, "cols", 0) or 0),
                         "direction": CX._direction_of(sess, board), "frames": int(getattr(rec, "n", 0) or 0),
                         "status": str(man.get("status") or ""), "incomplete": str(man.get("status") or "") == "incomplete",
                         "created_utc": man.get("created_utc"), "ended_utc": man.get("ended_utc"),
                         "calibration": man.get("calibration")}
            label = f"{quick.get('name', p.name)} · {_tr('ui.csv.kind.formal')} · {_tr('ui.csv.source.sim') if quick.get('sim') else _tr('ui.csv.source.real')} · {quick.get('rows', 0)}x{quick.get('cols', 0)} · {quick.get('frames', 0)}"
            out.append(SourceChoice(key=f"record:{path}", kind="formal_record", label=label, path=path,
                                    interrupted=bool(quick.get("incomplete")), quick=quick))
            seen_paths.add(str(p.resolve()).lower() if path else "")
        except Exception:
            pass
    # 2) recent formal records | ZH: 最近正式记录
    if store is not None:
        try:
            snap = store.read_recent_index()
            for ent in list(getattr(snap, "entries", []) or [])[:12]:
                path = str(ent.get("path") or "")
                if not path:
                    continue
                try:
                    keyp = str(Path(path).resolve()).lower()
                except Exception:
                    keyp = path.lower()
                if keyp in seen_paths or not Path(path).is_dir():
                    continue
                quick = _quick_record_info(path)
                if not quick:
                    continue
                seen_paths.add(keyp)
                label = f"{quick.get('name', Path(path).name)} · {_tr('ui.csv.kind.recent')} · {_tr('ui.csv.source.sim') if quick.get('sim') else _tr('ui.csv.source.real')} · {quick.get('frames', 0)}"
                out.append(SourceChoice(key=f"recent:{path}", kind="recent", label=label, path=path,
                                        interrupted=bool(quick.get("incomplete")), quick=quick))
        except Exception:
            pass
    # 3) drafts | ZH: 草稿（待保存/中断/录制中/整理中/保存中）
    if store is not None:
        try:
            drafts = store.scan_drafts(include_saved=False, include_empty=False)
        except Exception:
            drafts = []
        ready_states = ("ready",)
        interrupted_states = ("interrupted",)
        active_states = ("recording", "organizing", "saving")
        drafts = sorted(drafts, key=lambda d: (0 if getattr(d, "state", "") == "ready" else 1 if getattr(d, "state", "") == "interrupted" else 2, -float(getattr(d, "updated_ns", 0) or 0)))
        for d in drafts:
            state = str(getattr(d, "state", "") or "")
            if state not in ready_states + interrupted_states + active_states:
                continue
            name = str(getattr(d, "suggested_name", "") or getattr(d, "name_hint", "") or getattr(d, "label", "") or getattr(d, "draft_id", ""))
            board = getattr(d, "board", {}) or {}
            src_txt = _tr("ui.csv.source.sim") if str(getattr(d, "source", "") or board.get("source", "")) == "sim" else _tr("ui.csv.source.real")
            frames = int(getattr(d, "frames", 0) or 0)
            label = f"{name} · {_tr('ui.csv.kind.draft')} · {src_txt} · {frames}"
            if state in active_states:
                out.append(SourceChoice(key=f"draft:{d.draft_id}", kind="draft", label=label, draft_id=str(d.draft_id),
                                        available=False, reason=_tr("ui.csv.reason.draft_in_progress"),
                                        quick={"name": name, "state": state, "frames": frames}))
            else:
                out.append(SourceChoice(key=f"draft:{d.draft_id}", kind="draft", label=label, draft_id=str(d.draft_id),
                                        interrupted=(state == "interrupted"),
                                        quick={"name": name, "state": state, "frames": frames, "sim": str(getattr(d, "source", "") or board.get("source", "")) == "sim",
                                               "board": board, "session": getattr(d, "session", {}) or {}}))
    # 4) current frame (frozen at dialog open) | ZH: 冻结当前帧
    try:
        cur, b = capture_current_frame(host, hooks)
        if cur is not None:
            info = cur.summary()
            label = f"{info.get('name', 'live')} · {_tr('ui.csv.kind.current_frame')} · {_tr('ui.csv.source.sim') if info.get('sim') else _tr('ui.csv.source.real')} · {cur.rows}x{cur.cols} · #{cur.frame_index}"
            out.append(SourceChoice(key="current_frame", kind="current_frame", label=label, source=cur, is_live=True,
                                    quick={"name": info.get("name", "live"), "sim": info.get("sim"), "board": info.get("board", {}),
                                           "session": info.get("session", {}), "rows": cur.rows, "cols": cur.cols,
                                           "direction": cur.direction, "frames": 1, "calibration": cur.calibration,
                                           "frame_index": cur.frame_index, "captured_utc": cur.captured_utc}))
        else:
            out.append(SourceChoice(key="current_frame", kind="current_frame", label=_tr("ui.csv.kind.current_frame"),
                                    available=False, reason=_tr("ui.csv.reason.no_complete_frame"), is_live=True))
    except Exception:
        pass
    # 5) extra sources supplied by host/tests | ZH: 宿主/测试附加来源
    extras = extra_sources if extra_sources is not None else getattr(host, "csv_export_extra_sources", None)
    if callable(extras):
        try:
            extras = extras()
        except Exception:
            extras = None
    for item in list(extras or []):
        if isinstance(item, SourceChoice):
            out.append(item)
        elif isinstance(item, dict):
            try:
                out.append(SourceChoice(**item))
            except Exception:
                continue
    if not out:
        out.append(SourceChoice(key="none", kind="formal_record", label=_tr("ui.csv.reason.no_source"), available=False,
                                reason=_tr("ui.csv.reason.no_source")))
    return out


def csv_export_available(host) -> tuple:
    "ZH: 供主窗口命令/菜单可用性判断：有已打开记录、可用草稿或完整当前帧时可用；不构造快照、不扫描索引。 EN: Availability guard for the main window commands/menus: usable when a record is open, a draft is ready/interrupted or a complete current frame exists; does not capture snapshots or scan indexes."
    try:
        if getattr(host, "recording", None) is not None:
            return True, ""
    except Exception:
        pass
    store = _host_store(host)
    if store is not None:
        try:
            for d in store.scan_drafts(include_saved=False, include_empty=False):
                if str(getattr(d, "state", "") or "") in ("ready", "interrupted"):
                    return True, ""
        except Exception:
            pass
    try:
        b = _host_current_board(host)
        if b is not None and getattr(b, "latest_codes", None) is not None and int(getattr(b, "rows", 0) or 0) > 0:
            return True, ""
    except Exception:
        pass
    return False, _tr("ui.csv.reason.no_source")

# ---------------------------------------------------------------------------
# Export wizard dialog | ZH: 导出向导对话框
# ---------------------------------------------------------------------------
class CsvExportDialog(QDialog):
    """ZH: 独立 CSV 导出向导（非模态，可由主窗口从文件菜单/记录页/热图与趋势的“…”打开）。
    通过宿主对象读取 settings/recording/engine/recording_store/heat；不修改主窗口状态、不发布草稿、不写最近记录。
    EN: Standalone CSV export wizard (modeless; opened by the main window from File menu / records page /
    heat & trend context menus). Reads settings/recording/engine/recording_store/heat from the host; never
    mutates main-window state, never publishes drafts and never writes Recent."""

    def __init__(self, host, parent=None, *, prefill: Optional[dict] = None, sources=None,
                 hooks: Optional[CX.ExportHooks] = None, opener=None, settings=None):
        super().__init__(parent if parent is not None else (host if isinstance(host, QWidget) else None))
        self.host = host
        self.settings = settings if settings is not None else _host_settings(host)
        self._hooks = hooks if hooks is not None else _host_hooks(host)
        self._opener = opener
        self._extra_sources = list(sources) if sources is not None else None
        self._choices: list = []
        self._source = None
        self._source_choice: Optional[SourceChoice] = None
        self._source_serial = 0
        self._retired_sources: list = []
        self._plan: Optional[CX.ExportPlan] = None
        self._estimate: Optional[dict] = None
        self._pending_target: Optional[dict] = None
        self._last_preview: list = []
        self._last_sel: Optional[CX.Selection] = None
        self._applied_sig: Optional[str] = None
        self._preview_sig: Optional[str] = None
        self._preview_gen = 0
        self._preview_thread: Optional[threading.Thread] = None
        self._preview_source = None
        self._preview_holder: dict = {}
        self._job: Optional[CX.ExportJob] = None
        self._exporting = False
        self._result: Optional[CX.ExportResult] = None
        self._loading = True
        self._content_touched = False
        self._name_touched = False
        self._coord_touched = False
        self._mapping_info: dict = {}
        self._mapping_text = ""
        self._closed = False
        self._last_suggested = ""
        self._quick_frames = 0
        self._rows = 0
        self._cols = 0
        self._default_name = ""
        self._last_error_text = ""
        self._last_status_text = ""
        self._close_blocked_notice = False
        self.setWindowTitle(_tr("ui.csv.title"))
        self.setModal(False)
        self.setSizeGripEnabled(True)
        self.resize(1140, 940)
        self.setMinimumSize(680, 540)
        self._preview_pending = False
        self._export_done = False
        self._result_done = False
        self._build_ui()
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(220)
        self._preview_timer.timeout.connect(self._start_preview)
        self._preview_poll_timer = QTimer(self)
        self._preview_poll_timer.setInterval(50)
        self._preview_poll_timer.timeout.connect(self._poll_preview)
        self._job_timer = QTimer(self)
        self._job_timer.setInterval(100)
        self._job_timer.timeout.connect(self._poll_job)
        self._retranslate()
        self._load_initial_sources()
        self._init_location()
        self._apply_prefill(prefill or {})
        self._loading = False
        self._update_visibility()
        self._update_hints()
        try:
            _ACTIVE_DIALOGS.add(self)
        except Exception:
            pass
        self._start_preview()

    # ------------------------------------------------------------------ UI build | ZH: 界面构建
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(2, 2, 8, 2)
        self.body_lay.setSpacing(6)
        self.scroll.setWidget(self.body)
        root.addWidget(self.scroll, 1)

        # ---------------- source group | ZH: 来源组
        self.grp_source = QGroupBox()
        gs = QVBoxLayout(self.grp_source)
        gs.setContentsMargins(10, 6, 10, 6)
        gs.setSpacing(5)
        row = QHBoxLayout()
        self.source_label = QLabel()
        row.addWidget(self.source_label)
        self.source_combo = QComboBox()
        self.source_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        row.addWidget(self.source_combo, 1)
        self.refresh_btn = QPushButton()
        self.refresh_btn.clicked.connect(self._refresh_sources_clicked)
        row.addWidget(self.refresh_btn)
        gs.addLayout(row)
        self.source_info_label = QLabel()
        self.source_info_label.setWordWrap(True)
        self.source_info_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        gs.addWidget(self.source_info_label)
        self.source_reason_label = QLabel()
        self.source_reason_label.setWordWrap(True)
        self.source_reason_label.setObjectName("small")
        gs.addWidget(self.source_reason_label)
        self.mapping_label = QLabel()
        self.mapping_label.setWordWrap(True)
        self.mapping_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        gs.addWidget(self.mapping_label)
        self.ack_check = QCheckBox()
        self.ack_check.toggled.connect(self._on_ack_toggled)
        gs.addWidget(self.ack_check)
        self.body_lay.addWidget(self.grp_source)

        # ---------------- content group | ZH: 内容/范围/抽取组
        self.grp_content = QGroupBox()
        gc = QVBoxLayout(self.grp_content)
        gc.setContentsMargins(10, 6, 10, 6)
        gc.setSpacing(5)
        g1 = QGridLayout()
        g1.setHorizontalSpacing(8)
        g1.setVerticalSpacing(5)
        self.content_label = QLabel()
        self.content_combo = QComboBox()
        self.content_combo.currentIndexChanged.connect(self._on_content_changed)
        self.layout_label = QLabel()
        self.layout_combo = QComboBox()
        self.layout_combo.currentIndexChanged.connect(self._on_controls_changed)
        g1.addWidget(self.content_label, 0, 0)
        g1.addWidget(self.content_combo, 0, 1)
        g1.addWidget(self.layout_label, 0, 2)
        g1.addWidget(self.layout_combo, 0, 3)
        g1.setColumnStretch(1, 1)
        g1.setColumnStretch(3, 1)
        gc.addLayout(g1)
        self.coord_row = QWidget()
        cr = QHBoxLayout(self.coord_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(6)
        self.coord_label = QLabel()
        cr.addWidget(self.coord_label)
        self.coord_combo = QComboBox()
        self.coord_combo.currentIndexChanged.connect(self._on_coord_changed)
        cr.addWidget(self.coord_combo)
        self.coord_hint_label = QLabel()
        self.coord_hint_label.setObjectName("small")
        self.coord_hint_label.setWordWrap(True)
        gc.addWidget(self.coord_row)
        gc.addWidget(self.coord_hint_label)

        self.points_row = QWidget()
        pr = QHBoxLayout(self.points_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(6)
        self.points_label = QLabel()
        pr.addWidget(self.points_label)
        self.points_edit = QLineEdit()
        self.points_edit.textChanged.connect(self._on_controls_changed)
        pr.addWidget(self.points_edit, 1)
        self.points_hint_label = QLabel()
        self.points_hint_label.setObjectName("small")
        pr.addWidget(self.points_hint_label)
        gc.addWidget(self.points_row)

        self.range_rc_row = QWidget()
        rr = QHBoxLayout(self.range_rc_row)
        rr.setContentsMargins(0, 0, 0, 0)
        rr.setSpacing(6)
        self.range_rc_label = QLabel()
        rr.addWidget(self.range_rc_label)
        self.row_start_spin = QSpinBox()
        self.row_end_spin = QSpinBox()
        self.col_start_spin = QSpinBox()
        self.col_end_spin = QSpinBox()
        for sp in (self.row_start_spin, self.row_end_spin, self.col_start_spin, self.col_end_spin):
            sp.setRange(1, 1)
            sp.setMinimumWidth(64)
            sp.valueChanged.connect(self._on_controls_changed)
        self.row_range_label = QLabel()
        self.col_range_label = QLabel()
        rr.addWidget(self.row_range_label)
        rr.addWidget(self.row_start_spin)
        self.range_to_label1 = QLabel("–")
        rr.addWidget(self.range_to_label1)
        rr.addWidget(self.row_end_spin)
        rr.addSpacing(8)
        rr.addWidget(self.col_range_label)
        rr.addWidget(self.col_start_spin)
        self.range_to_label2 = QLabel("–")
        rr.addWidget(self.range_to_label2)
        rr.addWidget(self.col_end_spin)
        self.range_rc_hint_label = QLabel()
        self.range_rc_hint_label.setObjectName("small")
        rr.addWidget(self.range_rc_hint_label, 1)
        gc.addWidget(self.range_rc_row)

        self.frame_row = QWidget()
        fr = QHBoxLayout(self.frame_row)
        fr.setContentsMargins(0, 0, 0, 0)
        fr.setSpacing(6)
        self.frame_label = QLabel()
        fr.addWidget(self.frame_label)
        self.frame_spin = QSpinBox()
        self.frame_spin.setRange(0, 999_999_999)
        self.frame_spin.valueChanged.connect(self._on_controls_changed)
        fr.addWidget(self.frame_spin)
        self.frame_hint_label = QLabel()
        self.frame_hint_label.setObjectName("small")
        fr.addWidget(self.frame_hint_label, 1)
        gc.addWidget(self.frame_row)

        # range mode row | ZH: 范围模式
        self.range_row = QWidget()
        rg = QHBoxLayout(self.range_row)
        rg.setContentsMargins(0, 0, 0, 0)
        rg.setSpacing(6)
        self.range_label = QLabel()
        rg.addWidget(self.range_label)
        self.range_combo = QComboBox()
        self.range_combo.currentIndexChanged.connect(self._on_range_mode_changed)
        rg.addWidget(self.range_combo)
        self.range_hint_label = QLabel()
        self.range_hint_label.setObjectName("small")
        self.range_hint_label.setWordWrap(True)
        gc.addWidget(self.range_row)
        gc.addWidget(self.range_hint_label)

        self.range_time_row = QWidget()
        rt = QHBoxLayout(self.range_time_row)
        rt.setContentsMargins(0, 0, 0, 0)
        rt.setSpacing(6)
        self.time_start_label = QLabel()
        rt.addWidget(self.time_start_label)
        self.time_start_edit = QLineEdit()
        self.time_start_edit.setMaximumWidth(170)
        self.time_start_edit.textChanged.connect(self._on_controls_changed)
        rt.addWidget(self.time_start_edit)
        self.time_end_label = QLabel()
        rt.addWidget(self.time_end_label)
        self.time_end_edit = QLineEdit()
        self.time_end_edit.setMaximumWidth(170)
        self.time_end_edit.textChanged.connect(self._on_controls_changed)
        rt.addWidget(self.time_end_edit)
        self.time_end_inclusive_check = QCheckBox()
        self.time_end_inclusive_check.toggled.connect(self._on_controls_changed)
        rt.addWidget(self.time_end_inclusive_check)
        rt.addStretch(1)
        gc.addWidget(self.range_time_row)

        self.range_frames_row = QWidget()
        rf = QHBoxLayout(self.range_frames_row)
        rf.setContentsMargins(0, 0, 0, 0)
        rf.setSpacing(6)
        self.range_frames_label = QLabel()
        rf.addWidget(self.range_frames_label)
        self.frame_start_spin = QSpinBox()
        self.frame_start_spin.setRange(0, 999_999_999)
        self.frame_start_spin.valueChanged.connect(self._on_controls_changed)
        rf.addWidget(self.frame_start_spin)
        self.range_frames_to_label = QLabel("–")
        rf.addWidget(self.range_frames_to_label)
        self.frame_end_spin = QSpinBox()
        self.frame_end_spin.setRange(0, 999_999_999)
        self.frame_end_spin.valueChanged.connect(self._on_controls_changed)
        rf.addWidget(self.frame_end_spin)
        self.range_frames_hint_label = QLabel()
        self.range_frames_hint_label.setObjectName("small")
        rf.addWidget(self.range_frames_hint_label, 1)
        gc.addWidget(self.range_frames_row)

        self.range_last_row = QWidget()
        rl = QHBoxLayout(self.range_last_row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        self.range_last_label = QLabel()
        rl.addWidget(self.range_last_label)
        self.last_combo = QComboBox()
        self.last_combo.currentIndexChanged.connect(self._on_last_changed)
        rl.addWidget(self.last_combo)
        self.last_custom_spin = QDoubleSpinBox()
        self.last_custom_spin.setRange(0.05, 86400.0)
        self.last_custom_spin.setDecimals(2)
        self.last_custom_spin.setValue(10.0)
        self.last_custom_spin.setSuffix(" s")
        self.last_custom_spin.valueChanged.connect(self._on_controls_changed)
        rl.addWidget(self.last_custom_spin)
        self.range_last_hint_label = QLabel()
        self.range_last_hint_label.setObjectName("small")
        rl.addWidget(self.range_last_hint_label, 1)
        gc.addWidget(self.range_last_row)

        self.range_duration_row = QWidget()
        rd = QHBoxLayout(self.range_duration_row)
        rd.setContentsMargins(0, 0, 0, 0)
        rd.setSpacing(6)
        self.dur_start_label = QLabel()
        rd.addWidget(self.dur_start_label)
        self.dur_start_edit = QLineEdit()
        self.dur_start_edit.setMaximumWidth(160)
        self.dur_start_edit.textChanged.connect(self._on_controls_changed)
        rd.addWidget(self.dur_start_edit)
        self.dur_len_label = QLabel()
        rd.addWidget(self.dur_len_label)
        self.dur_len_edit = QLineEdit()
        self.dur_len_edit.setMaximumWidth(160)
        self.dur_len_edit.textChanged.connect(self._on_controls_changed)
        rd.addWidget(self.dur_len_edit)
        self.dur_end_inclusive_check = QCheckBox()
        self.dur_end_inclusive_check.toggled.connect(self._on_controls_changed)
        rd.addWidget(self.dur_end_inclusive_check)
        rd.addStretch(1)
        gc.addWidget(self.range_duration_row)

        self.extract_row = QWidget()
        er = QHBoxLayout(self.extract_row)
        er.setContentsMargins(0, 0, 0, 0)
        er.setSpacing(6)
        self.extract_label = QLabel()
        er.addWidget(self.extract_label)
        self.extract_combo = QComboBox()
        self.extract_combo.currentIndexChanged.connect(self._on_extract_mode_changed)
        er.addWidget(self.extract_combo)
        self.extract_n_spin = QSpinBox()
        self.extract_n_spin.setRange(2, 1_000_000)
        self.extract_n_spin.setValue(10)
        self.extract_n_spin.setMinimumWidth(72)
        self.extract_n_spin.valueChanged.connect(self._on_controls_changed)
        er.addWidget(self.extract_n_spin)
        self.extract_n_suffix = QLabel()
        er.addWidget(self.extract_n_suffix)
        self.extract_dt_edit = QLineEdit()
        self.extract_dt_edit.setMaximumWidth(170)
        self.extract_dt_edit.textChanged.connect(self._on_controls_changed)
        er.addWidget(self.extract_dt_edit)
        self.extract_note_label = QLabel()
        self.extract_note_label.setObjectName("small")
        self.extract_note_label.setWordWrap(True)
        er.addWidget(self.extract_note_label, 1)
        gc.addWidget(self.extract_row)

        self.plan_info_label = QLabel()
        self.plan_info_label.setWordWrap(True)
        self.plan_info_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        gc.addWidget(self.plan_info_label)
        self.body_lay.addWidget(self.grp_content)

        # ---------------- fields group | ZH: 字段组
        self.grp_fields = QGroupBox()
        gf = QGridLayout(self.grp_fields)
        gf.setContentsMargins(10, 8, 10, 8)
        gf.setHorizontalSpacing(10)
        gf.setVerticalSpacing(4)
        self.ohm_check = QCheckBox()
        self.code_check = QCheckBox()
        self.quality_check = QCheckBox()
        self.pressure_check = QCheckBox()
        self.unwrapped_check = QCheckBox()
        self.metadata_check = QCheckBox()
        self.split_check = QCheckBox()
        self.ohm_check.setChecked(True)
        self.metadata_check.setChecked(True)
        self.split_check.setChecked(True)
        for cb in (self.ohm_check, self.code_check, self.quality_check, self.pressure_check,
                   self.unwrapped_check, self.metadata_check, self.split_check):
            cb.toggled.connect(self._on_controls_changed)
        gf.addWidget(self.ohm_check, 0, 0)
        gf.addWidget(self.code_check, 0, 1)
        gf.addWidget(self.quality_check, 0, 2)
        gf.addWidget(self.pressure_check, 1, 0)
        gf.addWidget(self.unwrapped_check, 1, 1)
        gf.addWidget(self.metadata_check, 1, 2)
        gf.addWidget(self.split_check, 2, 0, 1, 2)
        self.fields_hint_label = QLabel()
        self.fields_hint_label.setWordWrap(True)
        self.fields_hint_label.setObjectName("small")
        gf.addWidget(self.fields_hint_label, 3, 0, 1, 3)
        self.body_lay.addWidget(self.grp_fields)

        # ---------------- location / estimate / preview group | ZH: 位置/估算/预览组
        self.grp_location = QGroupBox()
        gl = QVBoxLayout(self.grp_location)
        gl.setContentsMargins(10, 6, 10, 6)
        gl.setSpacing(5)
        lrow = QHBoxLayout()
        self.parent_label = QLabel()
        lrow.addWidget(self.parent_label)
        self.parent_edit = QLineEdit()
        self.parent_edit.textChanged.connect(self._on_location_changed)
        lrow.addWidget(self.parent_edit, 1)
        self.browse_btn = QPushButton()
        self.browse_btn.clicked.connect(self._browse_parent)
        lrow.addWidget(self.browse_btn)
        gl.addLayout(lrow)
        nrow = QHBoxLayout()
        self.name_label = QLabel()
        nrow.addWidget(self.name_label)
        self.name_edit = QLineEdit()
        self.name_edit.textChanged.connect(self._on_location_changed)
        self.name_edit.textEdited.connect(self._on_name_edited)
        nrow.addWidget(self.name_edit, 1)
        self.suggest_btn = QPushButton()
        self.suggest_btn.clicked.connect(self._apply_suggested_name)
        self.suggest_btn.setVisible(False)
        nrow.addWidget(self.suggest_btn)
        gl.addLayout(nrow)
        gl.addWidget(self.remember_check if hasattr(self, "remember_check") else self._make_remember_check(), 0, Qt.AlignLeft)
        self.target_label = QLabel()
        self.target_label.setWordWrap(True)
        self.target_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        gl.addWidget(self.target_label)
        self.target_status_label = QLabel()
        self.target_status_label.setWordWrap(True)
        gl.addWidget(self.target_status_label)
        crow = QHBoxLayout()
        self.chunk_label = QLabel()
        crow.addWidget(self.chunk_label)
        self.chunk_combo = QComboBox()
        self.chunk_combo.currentIndexChanged.connect(self._on_chunk_mode_changed)
        crow.addWidget(self.chunk_combo)
        self.chunk_bytes_spin = QSpinBox()
        self.chunk_bytes_spin.setRange(0, 1_000_000)
        self.chunk_bytes_spin.setValue(64)
        self.chunk_bytes_spin.setMinimumWidth(74)
        self.chunk_bytes_spin.valueChanged.connect(self._on_controls_changed)
        crow.addWidget(self.chunk_bytes_spin)
        self.chunk_bytes_suffix = QLabel()
        crow.addWidget(self.chunk_bytes_suffix)
        self.chunk_frames_spin = QSpinBox()
        self.chunk_frames_spin.setRange(0, 1_000_000_000)
        self.chunk_frames_spin.setValue(0)
        self.chunk_frames_spin.setMinimumWidth(90)
        self.chunk_frames_spin.valueChanged.connect(self._on_controls_changed)
        crow.addWidget(self.chunk_frames_spin)
        self.chunk_frames_suffix = QLabel()
        crow.addWidget(self.chunk_frames_suffix)
        self.chunk_seconds_spin = QDoubleSpinBox()
        self.chunk_seconds_spin.setRange(0.0, 1_000_000.0)
        self.chunk_seconds_spin.setDecimals(2)
        self.chunk_seconds_spin.setValue(0.0)
        self.chunk_seconds_spin.setMinimumWidth(90)
        self.chunk_seconds_spin.valueChanged.connect(self._on_controls_changed)
        crow.addWidget(self.chunk_seconds_spin)
        self.chunk_seconds_suffix = QLabel()
        crow.addWidget(self.chunk_seconds_suffix)
        crow.addStretch(1)
        gl.addLayout(crow)
        self.chunk_hint_label = QLabel()
        self.chunk_hint_label.setWordWrap(True)
        self.chunk_hint_label.setObjectName("small")
        gl.addWidget(self.chunk_hint_label)
        self.estimate_label = QLabel()
        self.estimate_label.setWordWrap(True)
        self.estimate_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        gl.addWidget(self.estimate_label)
        self.warn_label = QLabel()
        self.warn_label.setWordWrap(True)
        self.warn_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        gl.addWidget(self.warn_label)
        self.excel_warn_label = QLabel()
        self.excel_warn_label.setWordWrap(True)
        gl.addWidget(self.excel_warn_label)
        self.excel_check = QCheckBox()
        self.excel_check.toggled.connect(self._update_export_enabled)
        gl.addWidget(self.excel_check)
        self.preview_title_label = QLabel()
        gl.addWidget(self.preview_title_label)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(132)
        self.preview.setLineWrapMode(QPlainTextEdit.NoWrap)
        try:
            fixed = QFontDatabase.systemFont(QFontDatabase.FixedFont)
            self.preview.setFont(fixed)
        except Exception:
            pass
        gl.addWidget(self.preview)
        self.body_lay.addWidget(self.grp_location)
        self.body_lay.addStretch(1)

        # ---------------- bottom bar: progress/result/buttons | ZH: 底部进度/结果/按钮
        self.progress_widget = QWidget()
        pw = QVBoxLayout(self.progress_widget)
        pw.setContentsMargins(0, 2, 0, 2)
        pw.setSpacing(3)
        prow = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        prow.addWidget(self.progress_bar, 1)
        self.cancel_btn = QPushButton()
        self.cancel_btn.clicked.connect(self.cancel_export)
        self.cancel_btn.setVisible(False)
        prow.addWidget(self.cancel_btn)
        pw.addLayout(prow)
        self.progress_label = QLabel()
        self.progress_label.setWordWrap(True)
        self.progress_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        pw.addWidget(self.progress_label)
        self.progress_meta_label = QLabel()
        self.progress_meta_label.setWordWrap(True)
        self.progress_meta_label.setObjectName("small")
        pw.addWidget(self.progress_meta_label)
        root.addWidget(self.progress_widget)
        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.result_label.setVisible(False)
        root.addWidget(self.result_label)
        self.progress_widget.setVisible(False)
        brow = QHBoxLayout()
        self.open_folder_btn = QPushButton()
        self.open_folder_btn.clicked.connect(self._open_folder)
        self.open_folder_btn.setVisible(False)
        brow.addWidget(self.open_folder_btn)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        brow.addWidget(self.status_label, 1)
        self.export_btn = QPushButton()
        self.export_btn.setObjectName("primary")
        self.export_btn.setDefault(True)
        self.export_btn.clicked.connect(self._on_export_clicked)
        brow.addWidget(self.export_btn)
        self.close_btn = QPushButton()
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.close)
        brow.addWidget(self.close_btn)
        root.addLayout(brow)

    def _make_remember_check(self):
        self.remember_check = QCheckBox()
        self.remember_check.setChecked(_truthy(_settings_get(self.settings, SETTINGS_REMEMBER, "0")))
        self.remember_check.toggled.connect(lambda _c: None)
        return self.remember_check

    def _fill_combo(self, combo: QComboBox, items):
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for data, text in items:
            combo.addItem(str(text), data)
        combo.blockSignals(False)
        if current is not None:
            idx = combo.findData(current)
            if idx >= 0:
                combo.blockSignals(True)
                combo.setCurrentIndex(idx)
                combo.blockSignals(False)
                return
        combo.blockSignals(True)
        combo.setCurrentIndex(0 if combo.count() else -1)
        combo.blockSignals(False)

    def _retranslate(self) -> None:
        "ZH: 按当前语言刷新全部静态文案与动态摘要；主窗口切换语言后可调用。 EN: Refresh all static texts and dynamic summaries for the current language; the main window may call this after a language switch."
        self.setWindowTitle(_tr("ui.csv.title"))
        self.grp_source.setTitle(_tr("ui.csv.group.source"))
        self.grp_content.setTitle(_tr("ui.csv.group.content"))
        self.grp_fields.setTitle(_tr("ui.csv.group.fields"))
        self.grp_location.setTitle(_tr("ui.csv.group.location"))
        self.source_label.setText(_tr("ui.csv.source.label"))
        self.coord_label.setText(_tr("ui.csv.coord.label"))
        self.coord_hint_label.setText(_tr("ui.csv.coord.hint"))
        self._fill_combo(self.coord_combo, [
            ("sensor", _tr("ui.csv.coord.sensor")), ("board", _tr("ui.csv.coord.board")),
        ])
        self.refresh_btn.setText(_tr("ui.csv.btn.refresh"))
        self.refresh_btn.setToolTip(_tr("ui.csv.btn.refresh_tip"))
        self.ack_check.setText(_tr("ui.csv.ack.interrupted"))
        self.content_label.setText(_tr("ui.csv.content.label"))
        self.layout_label.setText(_tr("ui.csv.layout.label"))
        self.points_label.setText(_tr("ui.csv.points.label"))
        self.points_edit.setPlaceholderText(_tr("ui.csv.points.placeholder"))
        self.points_hint_label.setText(_tr("ui.csv.points.hint"))
        self.points_hint_label.setVisible(True)
        self.range_rc_label.setText(_tr("ui.csv.range.rc_label"))
        self.row_range_label.setText(_tr("ui.csv.range.rows"))
        self.col_range_label.setText(_tr("ui.csv.range.cols"))
        self.range_rc_hint_label.setText(_tr("ui.csv.range.rc_hint"))
        self.frame_label.setText(_tr("ui.csv.frame.label"))
        self.frame_hint_label.setText(_tr("ui.csv.frame.hint"))
        self.range_label.setText(_tr("ui.csv.range.label"))
        self.range_hint_label.setText(_tr("ui.csv.range.hint"))
        self.time_start_label.setText(_tr("ui.csv.range.time_start"))
        self.time_end_label.setText(_tr("ui.csv.range.time_end"))
        self.time_end_edit.setPlaceholderText(_tr("ui.csv.range.time_end_ph"))
        self.time_end_inclusive_check.setText(_tr("ui.csv.range.end_inclusive"))
        self.range_frames_label.setText(_tr("ui.csv.range.frames_label"))
        self.range_frames_hint_label.setText(_tr("ui.csv.range.frames_hint"))
        self.range_last_label.setText(_tr("ui.csv.range.last_label"))
        self.range_last_hint_label.setText(_tr("ui.csv.range.last_hint"))
        self.dur_start_label.setText(_tr("ui.csv.range.dur_start"))
        self.dur_len_label.setText(_tr("ui.csv.range.dur_len"))
        self.dur_end_inclusive_check.setText(_tr("ui.csv.range.end_inclusive"))
        self.extract_label.setText(_tr("ui.csv.extract.label"))
        self.extract_n_suffix.setText(_tr("ui.csv.extract.n_suffix"))
        self.ohm_check.setText(_tr("ui.csv.field.ohm"))
        self.code_check.setText(_tr("ui.csv.field.code"))
        self.quality_check.setText(_tr("ui.csv.field.quality"))
        self.pressure_check.setText(_tr("ui.csv.field.pressure"))
        self.unwrapped_check.setText(_tr("ui.csv.field.unwrapped"))
        self.metadata_check.setText(_tr("ui.csv.field.metadata"))
        self.split_check.setText(_tr("ui.csv.field.split"))
        self.parent_label.setText(_tr("ui.csv.loc.parent"))
        self.browse_btn.setText(_tr("ui.csv.btn.browse"))
        self.name_label.setText(_tr("ui.csv.loc.name"))
        self.suggest_btn.setText(_tr("ui.csv.btn.use_suggested"))
        self.remember_check.setText(_tr("ui.csv.loc.remember"))
        self.remember_check.setToolTip(_tr("ui.csv.loc.remember_tip"))
        self.chunk_label.setText(_tr("ui.csv.chunk.label"))
        self.chunk_bytes_suffix.setText(_tr("ui.csv.chunk.bytes_suffix"))
        self.chunk_frames_suffix.setText(_tr("ui.csv.chunk.frames_suffix"))
        self.chunk_seconds_suffix.setText(_tr("ui.csv.chunk.seconds_suffix"))
        self.preview_title_label.setText(_tr("ui.csv.preview.title"))
        self.export_btn.setText(_tr("ui.csv.btn.export"))
        self.close_btn.setText(_tr("ui.csv.btn.close"))
        self.cancel_btn.setText(_tr("ui.csv.btn.cancel_export"))
        self.open_folder_btn.setText(_tr("ui.csv.btn.open_folder"))
        # combos | ZH: 下拉项
        self._fill_combo(self.content_combo, [
            ("full_array", _tr("ui.csv.content.full_array")), ("points", _tr("ui.csv.content.points")),
            ("range", _tr("ui.csv.content.range")), ("frame", _tr("ui.csv.content.frame")),
            ("temperature", _tr("ui.csv.content.temperature")),
        ])
        self._fill_combo(self.range_combo, [
            ("all", _tr("ui.csv.range.mode.all")), ("time", _tr("ui.csv.range.mode.time")),
            ("frames", _tr("ui.csv.range.mode.frames")), ("last", _tr("ui.csv.range.mode.last")),
            ("duration", _tr("ui.csv.range.mode.duration")),
        ])
        self._fill_combo(self.last_combo, [
            (10.0, _tr("ui.csv.range.last_10s")), (60.0, _tr("ui.csv.range.last_60s")),
            (300.0, _tr("ui.csv.range.last_300s")), (0.0, _tr("ui.csv.range.last_custom")),
        ])
        self._fill_combo(self.extract_combo, [
            ("none", _tr("ui.csv.extract.none")), ("every_n", _tr("ui.csv.extract.every_n")),
            ("every_dt", _tr("ui.csv.extract.every_dt")),
        ])
        self._fill_combo(self.chunk_combo, [
            ("auto", _tr("ui.csv.chunk.auto")), ("single", _tr("ui.csv.chunk.single")),
            ("custom", _tr("ui.csv.chunk.custom")),
        ])
        self._refresh_layout_items(self.content_combo.currentData() or "full_array")
        # source combo labels | ZH: 来源下拉标签
        self._fill_source_combo()
        self._refresh_mapping_state(update_controls=False)
        self._retranslate_dynamic()

    def _retranslate_dynamic(self) -> None:
        self._refresh_mapping_state(update_controls=False)
        self._update_visibility()
        self._update_hints()
        self._refresh_source_summary()
        if self._plan is not None:
            self._apply_plan_success()
        elif self._last_error_text:
            self._apply_plan_error_text(self._last_error_text)
        self._refresh_result_text()
        if not self._exporting:
            self.status_label.setText(self._last_status_text or self._tr_status("ready"))

    def _tr_status(self, name: str, **params) -> str:
        return _tr("ui.csv.status." + name, **params)

    # ------------------------------------------------------------------ sources | ZH: 来源
    def _load_initial_sources(self):
        self._load_sources(preserve_key=None)

    def _load_sources(self, preserve_key: Optional[str]):
        choices = discover_sources(self.host, hooks=self._hooks, extra_sources=self._extra_sources)
        self._choices = choices
        self._fill_source_combo(preserve_key=preserve_key)

    def _fill_source_combo(self, preserve_key: Optional[str] = None):
        if not hasattr(self, "source_combo"):
            return
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        for i, choice in enumerate(self._choices):
            self.source_combo.addItem(choice.display(), choice.key)
        self.source_combo.blockSignals(False)

    def _default_choice_index(self) -> int:
        order = {"formal_record": 0, "recent": 1, "draft": 2, "current_frame": 3}
        best = -1
        best_rank = 99
        for i, c in enumerate(self._choices):
            if not c.available:
                continue
            rank = order.get(c.kind, 4)
            if rank < best_rank:
                best_rank = rank
                best = i
        return best

    def _refresh_sources_clicked(self):
        cur_key = self._source_choice.key if self._source_choice is not None else None
        self._load_sources(preserve_key=cur_key)
        idx = self._find_choice_index(cur_key) if cur_key else -1
        if idx < 0:
            idx = self._default_choice_index()
        if idx >= 0:
            self._loading = True
            self.source_combo.setCurrentIndex(idx)
            self._loading = False
            self._activate_choice(self._choices[idx], initial=False)

    def _find_choice_index(self, key: Optional[str]) -> int:
        if not key:
            return -1
        for i, c in enumerate(self._choices):
            if c.key == key:
                return i
        return -1

    def select_source(self, key: str) -> bool:
        "ZH: 以 key 或 key 前缀选择来源（供主窗口预填/测试）。 EN: Select a source by key or key prefix (used by main-window prefill/tests)."
        idx = self._find_choice_index(key)
        if idx < 0:
            for i, c in enumerate(self._choices):
                if c.key.startswith(key) or (c.path and c.path == key) or (c.draft_id and c.draft_id == key):
                    idx = i
                    break
        if idx < 0:
            return False
        self.source_combo.setCurrentIndex(idx)
        return True

    def _on_source_changed(self, index: int):
        if self._loading or self._exporting:
            return
        choice = self._choices[index] if 0 <= index < len(self._choices) else None
        self._activate_choice(choice, initial=False)

    def _on_ack_toggled(self, _checked: bool):
        if self._loading or self._exporting:
            return
        if self._source_choice is not None and self._source_choice.interrupted:
            self._activate_choice(self._source_choice, initial=False, keep_content=True)

    def _close_source(self, src):
        if src is None:
            return
        try:
            src.close()
        except Exception:
            pass

    def _retire_source(self, src):
        if src is None:
            return
        if self._preview_thread is not None and self._preview_thread.is_alive() and self._preview_source is src:
            self._retired_sources.append(src)
        else:
            self._close_source(src)

    def _flush_retired(self):
        if self._preview_thread is not None and self._preview_thread.is_alive():
            return
        keep = self._source
        for s in self._retired_sources:
            if s is not keep:
                self._close_source(s)
        self._retired_sources = []

    def _make_source(self, choice: SourceChoice, ack: bool):
        if choice.source is not None:
            return choice.source
        if choice.kind in ("formal_record", "recent"):
            return CX.open_record_source(choice.path, allow_incomplete=ack)
        if choice.kind == "draft":
            store = _host_store(self.host)
            if store is None:
                raise CX.CsvExportError("draft_not_available", "recording store is not available")
            return CX.open_draft_source(store, choice.draft_id, allow_incomplete=ack)
        raise CX.CsvExportError("unsupported_record", f"unsupported source kind {choice.kind!r}")

    def _activate_choice(self, choice: Optional[SourceChoice], *, initial: bool = False, keep_content: bool = False):
        old = self._source
        self._source = None
        self._source_choice = choice
        self._source_serial += 1
        if not keep_content:
            self._coord_touched = False
        self._plan = None
        self._estimate = None
        self._pending_target = None
        self._last_preview = []
        self._applied_sig = None
        self._last_error_text = ""
        self._quick_frames = 0
        self._rows = 0
        self._cols = 0
        self._mapping_info = {}
        self._mapping_text = ""
        self._retire_source(old)
        self.ack_check.blockSignals(True)
        self.ack_check.setVisible(bool(choice is not None and choice.interrupted))
        if choice is None or not choice.interrupted:
            self.ack_check.setChecked(False)
        self.ack_check.blockSignals(False)
        self.source_reason_label.setText("")
        if choice is None:
            self._set_status(self._tr_status("no_source"))
            self._update_export_enabled()
            return
        if not choice.available:
            self.source_reason_label.setText(choice.reason or _tr("ui.csv.reason.not_available"))
            self._set_status(choice.reason or _tr("ui.csv.reason.not_available"))
            self.plan_info_label.setText(_tr("ui.csv.plan.empty"))
            self._refresh_source_summary()
            self._update_export_enabled()
            return
        ack = bool(choice.interrupted and self.ack_check.isChecked())
        try:
            src = self._make_source(choice, ack)
        except CX.CsvExportError as exc:
            if choice.interrupted and not ack and exc.code in ("draft_incomplete_ack_required", "record_incomplete_ack_required"):
                self.source_reason_label.setText(_tr("ui.csv.ack.needed"))
                self.plan_info_label.setText(_tr("ui.csv.plan.empty"))
                self._refresh_source_summary()
                self._update_export_enabled()
                return
            self._last_error_text = _tr("ui.csv.err." + exc.code) if _has_key("ui.csv.err." + exc.code) else _tr("ui.csv.err.generic", _0=exc.message)
            self.source_reason_label.setText(self._last_error_text)
            self.plan_info_label.setText(_tr("ui.csv.plan.empty"))
            self._set_status(self._last_error_text)
            self._refresh_source_summary()
            self._update_export_enabled()
            return
        except Exception as exc:
            self._last_error_text = _tr("ui.csv.err.generic", _0=f"{type(exc).__name__}: {exc}")
            self.source_reason_label.setText(self._last_error_text)
            self._set_status(self._last_error_text)
            self._update_export_enabled()
            return
        self._source = src
        info = _source_quick_info(src)
        self._quick_frames = int(info.get("frames_total") or info.get("manifest_frames") or 0)
        if not keep_content:
            cidx = self.coord_combo.findData("sensor")
            self.coord_combo.blockSignals(True)
            self.coord_combo.setCurrentIndex(max(0, cidx))
            self.coord_combo.blockSignals(False)
        self._refresh_mapping_state(update_controls=False)
        if self._rows <= 0 or self._cols <= 0:
            self._rows = int(info.get("geometry", {}).get("rows") or info.get("rows") or src.rows or 0)
            self._cols = int(info.get("geometry", {}).get("cols") or info.get("cols") or src.cols or 0)
        for sp in (self.row_start_spin, self.row_end_spin):
            sp.setRange(1, max(1, self._rows))
        for sp in (self.col_start_spin, self.col_end_spin):
            sp.setRange(1, max(1, self._cols))
        self.row_start_spin.setValue(1)
        self.row_end_spin.setValue(max(1, self._rows))
        self.col_start_spin.setValue(1)
        self.col_end_spin.setValue(max(1, self._cols))
        if isinstance(src, CX.CurrentFrameSource):
            max_frame = max(0, int(getattr(src, "frame_index", 0) or 0))
        else:
            max_frame = max(0, self._quick_frames - 1) if self._quick_frames > 0 else 999_999_999
        self.frame_spin.setRange(0, max_frame)
        self.frame_start_spin.setRange(0, max_frame)
        self.frame_end_spin.setRange(0, max_frame)
        if not keep_content:
            self._content_touched = False
            # sensible default content/layout for the source | ZH: 按来源给默认内容/布局
            self.content_combo.blockSignals(True)
            idx_content = self.content_combo.findData("frame" if choice.kind == "current_frame" else "full_array")
            self.content_combo.setCurrentIndex(max(0, idx_content))
            self.content_combo.blockSignals(False)
            self._refresh_layout_items(self.content_combo.currentData() or "full_array")
        self._on_content_changed(defer_preview=True)
        if not self._content_touched and choice.kind == "current_frame":
            self.frame_spin.setValue(int(getattr(src, "frame_index", 0) or 0))
        elif not self._content_touched:
            try:
                replay_index = int(getattr(self.host, "replay_index", 0) or 0)
            except Exception:
                replay_index = 0
            self.frame_spin.setValue(max(0, min(max_frame, replay_index)))
        if not self._name_touched or not self.name_edit.text().strip():
            self._set_default_name()
        self._last_error_text = ""
        self.source_reason_label.setText("")
        self._refresh_source_summary()
        self._update_visibility()
        self._update_hints()
        if initial:
            return
        self._schedule_preview(80)

    def _injected_mapping(self):
        "ZH: 宿主注入的映射/几何适配器（host.csv_export_mapping，可调用或 dict）。只用于“当前帧/合成当前帧”源；记录/草稿必须使用自身 manifest 冻结的映射，绝不被当前板/库覆盖。 EN: Host-injected mapping/geometry adapter (host.csv_export_mapping, callable or dict). Applies only to current-frame/synthetic current-frame sources; records/drafts must use their own frozen manifest mapping and are never overridden by the current board/library."
        src = getattr(self, "_source", None)
        kind = str(getattr(src, "kind", "") or "")
        if src is not None and kind not in ("current_frame", "synthetic"):
            return None
        # P0: current-frame export must fail loudly when the displayed last frame belongs to a previous session/profile mapping.
        if kind == "current_frame":
            errfn = getattr(self.host, "csv_export_current_frame_error", None)
            if callable(errfn):
                try:
                    err = str(errfn() or "")
                except Exception as exc:
                    err = type(exc).__name__ + ": " + str(exc)
                if err:
                    raise CX.CsvExportError("mapping_conflict", err)
        v = getattr(self.host, "csv_export_mapping", None)
        if v is None:
            return None
        try:
            if callable(v):
                v = v()
            if hasattr(v, "to_dict"):
                v = v.to_dict()
        except Exception:
            return None
        return v if isinstance(v, dict) else None

    def _mapping_label_text(self, res, info: dict, space: str) -> str:
        board = info.get("board_raw_size") or {}
        out = info.get("output_size") or {}
        sensor = info.get("sensor_size") or {}
        br, bc = int(board.get("rows") or 0), int(board.get("cols") or 0)
        orow, ocol = int(out.get("rows") or 0), int(out.get("cols") or 0)
        srow, scol = int(sensor.get("rows") or 0), int(sensor.get("cols") or 0)
        bpts = br * bc
        opts = orow * ocol
        effective = str(info.get("coordinate_space") or "")
        ver = str(info.get("version") or "—")
        fmt = lambda xs: ",".join(str(int(x)) for x in xs) if xs else "—"
        if effective == "sensor":
            text = _tr("ui.csv.mapping.sensor", _0=br, _1=bc, _2=srow, _3=scol, _4=opts, _5=opts + 5,
                       _6=fmt(info.get("unused_board_rows") or []), _7=fmt(info.get("unused_board_cols") or []),
                       _8=ver, _9=bpts, _10=bpts + 5)
        elif effective == "board_diagnostic":
            text = _tr("ui.csv.mapping.diagnostic", _0=br, _1=bc, _2=bpts, _3=bpts + 5, _4=srow, _5=scol, _6=srow * scol, _7=ver)
            if not info.get("mapping_complete") or not info.get("valid", True):
                text += " " + _tr("ui.csv.mapping.diag_incomplete")
        elif effective == "board_identity":
            text = _tr("ui.csv.mapping.diagnostic_none", _0=br, _1=bc, _2=bpts, _3=bpts + 5)
        else:
            text = _tr("ui.csv.mapping.identity", _0=br, _1=bc, _2=bpts, _3=bpts + 5)
        if info.get("axis_swap"):
            text += " " + _tr("ui.csv.mapping.axis_swap")
        return text

    def _refresh_mapping_state(self, update_controls: bool = True):
        "ZH: 依据当前来源与坐标空间解析输出几何（传感器坐标/板端诊断），更新映射说明与行列范围上限。 EN: Resolve output geometry (sensor coords / board diagnostic) for the current source and coordinate space; refresh mapping text and row/col limits."
        src = self._source
        if src is None:
            self._mapping_info = {}
            self._mapping_text = _tr("ui.csv.mapping.none")
            self.mapping_label.setText(self._mapping_text)
            return
        old_r, old_c = int(self._rows or 0), int(self._cols or 0)
        space = str(self.coord_combo.currentData() or "sensor")
        try:
            res = CX.resolve_export_mapping(src, space, injected=self._injected_mapping())
            info = res.summary()
            self._mapping_info = info
            self._mapping_text = self._mapping_label_text(res, info, space)
            out = info.get("output_size") or {}
            self._rows = int(out.get("rows") or src.rows)
            self._cols = int(out.get("cols") or src.cols)
        except CX.CsvExportError as exc:
            self._mapping_info = {}
            self._mapping_text = self._error_text(exc.code, exc.message)
            try:
                self._rows, self._cols = int(src.rows), int(src.cols)
            except Exception:
                pass
        except Exception as exc:
            self._mapping_info = {}
            self._mapping_text = _tr("ui.csv.err.generic", _0=f"{type(exc).__name__}: {exc}")
        self.mapping_label.setText(self._mapping_text)
        if update_controls and self._rows > 0 and self._cols > 0:
            self._loading = True
            try:
                for sp in (self.row_start_spin, self.row_end_spin):
                    sp.setRange(1, max(1, self._rows))
                for sp in (self.col_start_spin, self.col_end_spin):
                    sp.setRange(1, max(1, self._cols))
                if self.row_start_spin.value() == 1 and self.row_end_spin.value() == max(1, old_r):
                    self.row_end_spin.setValue(max(1, self._rows))
                if self.col_start_spin.value() == 1 and self.col_end_spin.value() == max(1, old_c):
                    self.col_end_spin.setValue(max(1, self._cols))
            finally:
                self._loading = False

    def _on_coord_changed(self, _index=None):
        if self._loading or self._exporting:
            return
        self._coord_touched = True
        self._refresh_mapping_state(update_controls=True)
        if not self._name_touched:
            self._set_default_name()
        self._on_controls_changed()

    def _on_content_changed(self, _index=None, *, defer_preview: bool = False):
        if self._loading or self._exporting:
            return
        if _index is not None and not getattr(self, "_in_content_programmatic", False):
            self._content_touched = True
        content = self.content_combo.currentData() or "full_array"
        self._refresh_layout_items(content)
        self._refresh_range_items(content)
        if content == "points" and not self.points_edit.text().strip():
            self._prefill_points_from_host()
        if not self._name_touched:
            self._set_default_name()
        self._update_visibility()
        self._update_hints()
        if not defer_preview:
            self._on_controls_changed()

    def _prefill_points_from_host(self):
        try:
            heat = getattr(self.host, "heat", None)
            if heat is not None and hasattr(heat, "sel_r") and hasattr(heat, "sel_c") and self._rows and self._cols:
                text = CX.format_cell_ref(int(heat.sel_r), int(heat.sel_c), self._rows, self._cols)
                self.points_edit.blockSignals(True)
                self.points_edit.setText(text)
                self.points_edit.blockSignals(False)
        except Exception:
            pass

    def _refresh_layout_items(self, content: str, preferred: Optional[str] = None):
        if content == "temperature":
            items = []
        elif content == "points":
            items = [("wide", "ui.csv.layout.wide"), ("long", "ui.csv.layout.long")]
        else:
            items = [("wide", "ui.csv.layout.wide"), ("long", "ui.csv.layout.long"), ("matrix", "ui.csv.layout.matrix")]
        cur = preferred or self.layout_combo.currentData()
        if not items:
            self.layout_combo.blockSignals(True)
            self.layout_combo.clear()
            self.layout_combo.addItem(_tr("ui.csv.layout.events"), "events")
            self.layout_combo.setCurrentIndex(0)
            self.layout_combo.blockSignals(False)
            return
        data = [d for d, _ in items]
        if cur not in data:
            if content == "frame":
                cur = "matrix" if "matrix" in data else "wide"
            else:
                cur = "wide"
        self.layout_combo.blockSignals(True)
        self.layout_combo.clear()
        for d, key in items:
            self.layout_combo.addItem(_tr(key), d)
        idx = self.layout_combo.findData(cur)
        self.layout_combo.setCurrentIndex(max(0, idx))
        self.layout_combo.blockSignals(False)

    def _refresh_range_items(self, content: str):
        modes = [("all", "ui.csv.range.mode.all"), ("time", "ui.csv.range.mode.time")]
        if content != "temperature":
            modes.append(("frames", "ui.csv.range.mode.frames"))
        modes += [("last", "ui.csv.range.mode.last"), ("duration", "ui.csv.range.mode.duration")]
        cur = self.range_combo.currentData()
        allowed = [d for d, _ in modes]
        if cur not in allowed:
            cur = "all"
        self.range_combo.blockSignals(True)
        self.range_combo.clear()
        for d, key in modes:
            self.range_combo.addItem(_tr(key), d)
        self.range_combo.setCurrentIndex(max(0, self.range_combo.findData(cur)))
        self.range_combo.blockSignals(False)

    def _set_default_name(self):
        if self._source is None:
            self._default_name = ""
            return
        try:
            info = _source_quick_info(self._source)
            content = self.content_combo.currentData() or "full_array"
            out_geom = self._mapping_info.get("output_size") if self._mapping_info else None
            eff_space = self._mapping_info.get("coordinate_space") if self._mapping_info else None
            self._default_name = CX.default_export_name(info, content, output_geometry=out_geom,
                                                       coordinate_space=eff_space, mapping_present=bool(self._mapping_info.get("present")))
        except Exception:
            self._default_name = ""
        if self._default_name:
            self._name_touched = False
            self.name_edit.blockSignals(True)
            self.name_edit.setText(self._default_name)
            self.name_edit.blockSignals(False)

    def _init_location(self):
        start, source_key = resolve_start_dir(self.settings, self._hooks)
        self.parent_edit.blockSignals(True)
        self.parent_edit.setText(start)
        self.parent_edit.blockSignals(False)
        self._start_dir_source = source_key
        self.remember_check.blockSignals(True)
        self.remember_check.setChecked(_truthy(_settings_get(self.settings, SETTINGS_REMEMBER, "0")))
        self.remember_check.blockSignals(False)

    def _browse_parent(self):
        start = self.parent_edit.text().strip() or default_documents_dir(self._hooks)
        path = QFileDialog.getExistingDirectory(self, _tr("ui.csv.loc.browse_title"), start)
        if path:
            self.parent_edit.setText(str(path))

    def _on_name_edited(self, _text: str):
        self._name_touched = True

    def _apply_suggested_name(self):
        if self._last_suggested:
            self._name_touched = True
            self.name_edit.setText(self._last_suggested)

    def _apply_prefill(self, prefill: dict):
        if not prefill:
            idx = self._default_choice_index()
            if idx >= 0:
                self.source_combo.blockSignals(True)
                self.source_combo.setCurrentIndex(idx)
                self.source_combo.blockSignals(False)
                self._activate_choice(self._choices[idx], initial=True)
            else:
                self._activate_choice(self._choices[0] if self._choices else None, initial=True)
            return
        self._loading = True
        # source | ZH: 来源
        idx = -1
        if prefill.get("source_key"):
            idx = self._find_choice_index(str(prefill["source_key"]))
            if idx < 0:
                for i, c in enumerate(self._choices):
                    if c.key.startswith(str(prefill["source_key"])):
                        idx = i
                        break
        if idx < 0:
            idx = self._default_choice_index()
        if idx >= 0:
            self.source_combo.blockSignals(True)
            self.source_combo.setCurrentIndex(idx)
            self.source_combo.blockSignals(False)
            self._activate_choice(self._choices[idx], initial=True)
        # content | ZH: 内容
        if prefill.get("coordinate_space") is not None:
            cidx = self.coord_combo.findData(str(prefill["coordinate_space"]))
            if cidx >= 0:
                self.coord_combo.blockSignals(True)
                self.coord_combo.setCurrentIndex(cidx)
                self.coord_combo.blockSignals(False)
                self._coord_touched = True
                self._refresh_mapping_state(update_controls=False)
        content = prefill.get("content")
        if content is None and prefill.get("points"):
            content = "points"
        if content is not None:
            cidx = self.content_combo.findData(str(content))
            if cidx >= 0:
                self.content_combo.blockSignals(True)
                self.content_combo.setCurrentIndex(cidx)
                self.content_combo.blockSignals(False)
                self._content_touched = True
                self._refresh_layout_items(str(content), preferred=prefill.get("layout"))
                self._refresh_range_items(str(content))
        elif prefill.get("layout"):
            self._refresh_layout_items(self.content_combo.currentData() or "full_array", preferred=str(prefill["layout"]))
        if prefill.get("layout"):
            lidx = self.layout_combo.findData(str(prefill["layout"]))
            if lidx >= 0:
                self.layout_combo.blockSignals(True)
                self.layout_combo.setCurrentIndex(lidx)
                self.layout_combo.blockSignals(False)
        # points | ZH: 测点
        pts = prefill.get("points_text") or prefill.get("points")
        if pts is not None:
            if isinstance(pts, str):
                text = pts
            else:
                try:
                    text = ",".join(CX.format_cell_ref(int(r), int(c), self._rows, self._cols) for r, c in pts)
                except Exception:
                    text = ""
            self.points_edit.blockSignals(True)
            self.points_edit.setText(text)
            self.points_edit.blockSignals(False)
            cidx = self.content_combo.findData("points")
            if content is None and cidx >= 0:
                self.content_combo.blockSignals(True)
                self.content_combo.setCurrentIndex(cidx)
                self.content_combo.blockSignals(False)
                self._content_touched = True
                self._refresh_layout_items("points")
                self._refresh_range_items("points")
        # ranges/rows/cols | ZH: 行列范围
        if prefill.get("rows") is not None:
            rr = prefill["rows"]
            try:
                self.row_start_spin.setValue(int(rr[0]) + 1)
                self.row_end_spin.setValue(int(rr[1]) + 1)
            except Exception:
                pass
        if prefill.get("cols") is not None:
            cc = prefill["cols"]
            try:
                self.col_start_spin.setValue(int(cc[0]) + 1)
                self.col_end_spin.setValue(int(cc[1]) + 1)
            except Exception:
                pass
        if prefill.get("frame_index") is not None:
            try:
                self.frame_spin.setValue(int(prefill["frame_index"]))
            except Exception:
                pass
        # range | ZH: 范围
        rng = prefill.get("range")
        if isinstance(rng, dict):
            mode = str(rng.get("mode", "all"))
            ridx = self.range_combo.findData(mode)
            if ridx >= 0:
                self.range_combo.blockSignals(True)
                self.range_combo.setCurrentIndex(ridx)
                self.range_combo.blockSignals(False)
            if rng.get("start_s") is not None:
                self.time_start_edit.setText(CX.format_hms(float(rng["start_s"])))
            if rng.get("end_s") is not None:
                self.time_end_edit.setText(CX.format_hms(float(rng["end_s"])))
            self.time_end_inclusive_check.setChecked(bool(rng.get("end_inclusive", False)))
            if rng.get("start_frame") is not None:
                self.frame_start_spin.setValue(int(rng["start_frame"]))
            if rng.get("end_frame") is not None:
                self.frame_end_spin.setValue(int(rng["end_frame"]))
            if rng.get("seconds") is not None:
                match = -1
                for i in range(self.last_combo.count()):
                    if self.last_combo.itemData(i) and abs(float(self.last_combo.itemData(i)) - float(rng["seconds"])) < 1e-9:
                        match = i
                if match >= 0:
                    self.last_combo.setCurrentIndex(match)
                else:
                    self.last_combo.setCurrentIndex(self.last_combo.findData(0.0))
                    self.last_custom_spin.setValue(float(rng["seconds"]))
            if rng.get("duration_s") is not None:
                self.dur_start_edit.setText(CX.format_hms(float(rng.get("start_s") or 0.0)))
                self.dur_len_edit.setText(CX.format_hms(float(rng["duration_s"])))
                self.dur_end_inclusive_check.setChecked(bool(rng.get("end_inclusive", False)))
        # extraction | ZH: 抽取
        ext = prefill.get("extraction")
        if isinstance(ext, dict):
            em = str(ext.get("mode", "none"))
            eidx = self.extract_combo.findData(em)
            if eidx >= 0:
                self.extract_combo.setCurrentIndex(eidx)
            if ext.get("every_n") is not None:
                self.extract_n_spin.setValue(max(2, int(ext["every_n"])))
            if ext.get("dt_s") is not None:
                self.extract_dt_edit.setText(CX.format_hms(float(ext["dt_s"])))
        # measures | ZH: 字段
        if prefill.get("measures") is not None:
            ms = list(prefill["measures"])
            self.ohm_check.setChecked("ohm" in ms)
            self.code_check.setChecked("code" in ms)
            self.quality_check.setChecked("quality" in ms)
            self.pressure_check.setChecked("pressure" in ms)
        if prefill.get("include_unwrapped") is not None:
            self.unwrapped_check.setChecked(bool(prefill["include_unwrapped"]))
        if prefill.get("metadata") is not None:
            self.metadata_check.setChecked(bool(prefill["metadata"]))
        if prefill.get("split_columns") is not None:
            self.split_check.setChecked(bool(prefill["split_columns"]))
        ch = prefill.get("chunks")
        if isinstance(ch, dict):
            cm = str(ch.get("mode", "auto"))
            cidx = self.chunk_combo.findData(cm)
            if cidx >= 0:
                self.chunk_combo.setCurrentIndex(cidx)
            if ch.get("custom_bytes"):
                self.chunk_bytes_spin.setValue(max(1, int(round(float(ch["custom_bytes"]) / (1024 * 1024)))))
            if ch.get("custom_frames"):
                self.chunk_frames_spin.setValue(int(ch["custom_frames"]))
            if ch.get("custom_seconds"):
                self.chunk_seconds_spin.setValue(float(ch["custom_seconds"]))
        if prefill.get("parent_dir"):
            self.parent_edit.blockSignals(True)
            self.parent_edit.setText(str(prefill["parent_dir"]))
            self.parent_edit.blockSignals(False)
        if prefill.get("name"):
            self._name_touched = True
            self.name_edit.blockSignals(True)
            self.name_edit.setText(str(prefill["name"]))
            self.name_edit.blockSignals(False)
        self._loading = False

    # ------------------------------------------------------------------ form state | ZH: 表单状态
    def _on_range_mode_changed(self, _index=None):
        if self._loading or self._exporting:
            return
        self._update_visibility()
        self._on_controls_changed()

    def _on_last_changed(self, _index=None):
        if self._loading or self._exporting:
            return
        self._update_visibility()
        self._on_controls_changed()

    def _on_extract_mode_changed(self, _index=None):
        if self._loading or self._exporting:
            return
        self._update_visibility()
        self._on_controls_changed()

    def _on_chunk_mode_changed(self, _index=None):
        if self._loading or self._exporting:
            return
        self._update_visibility()
        self._on_controls_changed()

    def _on_controls_changed(self, *_args):
        if self._loading or self._exporting:
            return
        self._applied_sig = None
        self._update_visibility()
        self._update_hints()
        self.export_btn.setEnabled(False)
        self.plan_info_label.setText(_tr("ui.csv.plan.calculating"))
        self.estimate_label.setText(_tr("ui.csv.estimate.calculating"))
        self.target_status_label.setText(_tr("ui.csv.status.calculating"))
        self._set_status(self._tr_status("calculating"))
        self._schedule_preview()

    def _on_location_changed(self, *_args):
        if self._loading or self._exporting:
            return
        self._applied_sig = None
        self.export_btn.setEnabled(False)
        self.target_status_label.setText(_tr("ui.csv.status.calculating"))
        self._set_status(self._tr_status("calculating"))
        self._schedule_preview()

    def _update_visibility(self):
        content = self.content_combo.currentData() or "full_array"
        layout = self.layout_combo.currentData() or "wide"
        self.points_row.setVisible(content == "points")
        self.range_rc_row.setVisible(content == "range")
        self.frame_row.setVisible(content == "frame")
        self.range_row.setVisible(content != "frame")
        self.extract_row.setVisible(content not in ("frame", "temperature"))
        self.layout_label.setVisible(content != "temperature")
        self.layout_combo.setVisible(content != "temperature")
        mode = self.range_combo.currentData() if content != "frame" else None
        self.range_time_row.setVisible(mode == "time")
        self.range_frames_row.setVisible(mode == "frames")
        self.range_last_row.setVisible(mode == "last")
        self.range_duration_row.setVisible(mode == "duration")
        self.last_custom_spin.setVisible(mode == "last" and self.last_combo.currentData() in (0, 0.0, None))
        cm = self.chunk_combo.currentData() or "auto"
        custom = cm == "custom"
        for w in (self.chunk_bytes_spin, self.chunk_bytes_suffix, self.chunk_frames_spin,
                  self.chunk_frames_suffix, self.chunk_seconds_spin, self.chunk_seconds_suffix):
            w.setVisible(custom)
        self.split_check.setVisible(layout in ("wide", "matrix") and content != "temperature")
        self.split_check.setEnabled(layout in ("wide", "matrix") and content != "temperature")
        em = self.extract_combo.currentData() or "none"
        self.extract_n_spin.setVisible(content not in ("frame", "temperature") and em == "every_n")
        self.extract_n_suffix.setVisible(content not in ("frame", "temperature") and em == "every_n")
        self.extract_dt_edit.setVisible(content not in ("frame", "temperature") and em == "every_dt")
        self.time_end_inclusive_check.setEnabled(bool(self.time_end_edit.text().strip()))

    def _selected_points_count(self) -> tuple:
        content = self.content_combo.currentData() or "full_array"
        try:
            if content == "points":
                pts = CX.parse_cell_refs(self.points_edit.text(), self._rows, self._cols)
                return len(pts), ""
            if content == "range":
                r0 = int(self.row_start_spin.value()); r1 = int(self.row_end_spin.value())
                c0 = int(self.col_start_spin.value()); c1 = int(self.col_end_spin.value())
                if r1 < r0 or c1 < c0:
                    return 0, _tr("ui.csv.err.invalid_range")
                return (r1 - r0 + 1) * (c1 - c0 + 1), ""
        except CX.CsvExportError as exc:
            return 0, self._error_text(exc.code, exc.message)
        except Exception:
            return 0, _tr("ui.csv.err.invalid_range")
        return max(0, self._rows * self._cols), ""

    def _update_hints(self):
        content = self.content_combo.currentData() or "full_array"
        layout = self.layout_combo.currentData() or "wide"
        em = self.extract_combo.currentData() or "none"
        if content == "points":
            n, err = self._selected_points_count()
            self.points_hint_label.setText(err if err else _tr("ui.csv.points.count", _0=n))
        elif content == "range":
            n, err = self._selected_points_count()
            self.range_rc_hint_label.setText(err if err else _tr("ui.csv.points.count", _0=n))
        if content in ("frame", "temperature"):
            self.extract_note_label.setText(_tr("ui.csv.extract.not_applicable"))
        elif em == "none":
            self.extract_note_label.setText(_tr("ui.csv.extract.hint"))
        else:
            self.extract_note_label.setText(_tr("ui.csv.extract.sampled_note"))
        if content == "frame":
            if isinstance(self._source, CX.CurrentFrameSource):
                self.frame_hint_label.setText(_tr("ui.csv.frame.hint_frozen", _0=int(self._source.frame_index), _1=int(self._source.seq)))
            else:
                self.frame_hint_label.setText(_tr("ui.csv.frame.hint", _0=max(0, int(self._quick_frames or 1) - 1), _1=int(self._quick_frames or 1)))
        # fields hint | ZH: 字段提示
        n_pts, err = self._selected_points_count()
        measures = [m for m, cb in (("ohm", self.ohm_check), ("code", self.code_check), ("quality", self.quality_check), ("pressure", self.pressure_check)) if cb.isChecked()]
        n_meas = len(measures)
        frame_keys = 5 + (1 if self.unwrapped_check.isChecked() else 0)
        W = CX.coord_width(max(1, self._rows), max(1, self._cols))
        if layout == "long":
            cols_n = frame_keys + 2 + n_meas
            frames = int(self._quick_frames or 0)
            rows_total = frames * n_pts if frames > 0 else 0
            rows_note = _tr("ui.csv.field.rows_long", _0=frames if frames else "?", _1=n_pts, _2=rows_total if frames else "?")
        elif layout == "matrix":
            cols_n = frame_keys + 1 + max(1, self._cols) * n_meas
            rows_note = _tr("ui.csv.field.rows_matrix", _0=max(1, int(self.row_end_spin.value()) - int(self.row_start_spin.value()) + 1))
        else:
            cols_n = frame_keys + n_pts * n_meas
            rows_note = _tr("ui.csv.field.rows_wide")
        total_pts = max(1, self._rows * self._cols)
        text = _tr("ui.csv.field.hint", _0=n_pts, _1=total_pts, _2=n_meas, _3=cols_n) + " " + rows_note
        if not measures:
            text += " " + _tr("ui.csv.err.no_measures")
        if layout == "long" and int(self._quick_frames or 0) * n_pts > 1_000_000:
            text += " " + _tr("ui.csv.field.long_warn")
        self.fields_hint_label.setText(text)
        # chunk hint | ZH: 分卷提示
        cm = self.chunk_combo.currentData() or "auto"
        if cm == "auto":
            hint = _tr("ui.csv.chunk.auto_hint")
        elif cm == "single":
            hint = _tr("ui.csv.chunk.single_hint")
        else:
            hint = _tr("ui.csv.chunk.custom_hint")
        if layout == "long" and int(self._quick_frames or 0) * n_pts >= 1_000_000:
            hint += " " + _tr("ui.csv.chunk.long_hint")
        if layout in ("wide", "matrix") and cols_n > CX.EXCEL_MAX_COLUMNS:
            hint += " " + _tr("ui.csv.chunk.col_hint", _0=CX.EXCEL_MAX_COLUMNS)
        self.chunk_hint_label.setText(hint)

    def _refresh_source_summary(self):
        src = self._source
        choice = self._source_choice
        if src is None:
            if choice is not None and choice.quick:
                q = choice.quick
                self.source_info_label.setText(_tr("ui.csv.src.unavailable", _0=choice.label or choice.key, _1=choice.reason or _tr("ui.csv.reason.not_available")))
            elif choice is not None:
                self.source_info_label.setText(choice.label + (" — " + choice.reason if choice.reason else ""))
            else:
                self.source_info_label.setText(_tr("ui.csv.src.none"))
            return
        info = _source_quick_info(src)
        if not info:
            return
        geom = info.get("geometry") or {}
        rows = int(geom.get("rows") or src.rows or 0)
        cols = int(geom.get("cols") or src.cols or 0)
        line1 = _tr("ui.csv.src.line1", _0=info.get("name") or "—", _1=_source_kind_text(info), _2=_sim_text(info),
                    _3=_board_text(info.get("board") or {}), _4=f"{rows}×{cols}", _5=info.get("direction") or "—")
        plan_ok = self._plan is not None and self._applied_sig is not None
        frames = int(self._plan.range_resolved.get("frames_total") or 0) if plan_ok else int(info.get("frames_total") or info.get("manifest_frames") or 0)
        dur = self._plan.range_resolved.get("experiment_duration_s") if plan_ok else info.get("experiment_duration_s")
        if isinstance(src, CX.CurrentFrameSource):
            sess = info.get("session") or {}
            line2 = _tr("ui.csv.src.line2_frozen", _0=sess.get("sid", "—"), _1=int(src.frame_index), _2=int(src.seq), _3=src.captured_utc or "—", _4=src.direction)
        else:
            sess = info.get("session") or {}
            start = info.get("created_utc") or "—"
            end = info.get("ended_utc") or "—"
            line2 = _tr("ui.csv.src.line2", _0=sess.get("sid", "—"), _1=frames, _2=start, _3=end, _4=_fmt_seconds(dur))
        cal = info.get("calibration") or {}
        if cal.get("present"):
            line3 = _tr("ui.csv.src.line3", _0=cal.get("sensor_id") or "—", _1=cal.get("version") or "—", _2=cal.get("method") or "pchip")
        else:
            line3 = _tr("ui.csv.src.no_cal")
        lines = [line1, line2, line3]
        if info.get("incomplete") or getattr(src, "incomplete", False):
            lines.append(_tr("ui.csv.src.incomplete"))
        if isinstance(src, CX.CurrentFrameSource):
            lines.append(_tr("ui.csv.src.frozen_note"))
        self.source_info_label.setText("\n".join(lines))

    def _set_status(self, text: str):
        self._last_status_text = str(text or "")
        try:
            self.status_label.setText(self._last_status_text)
        except Exception:
            pass

    def _error_text(self, code: str, message: str = "") -> str:
        key = "ui.csv.err." + str(code or "generic")
        if _has_key(key):
            return _tr(key, _0=str(message or ""))
        return _tr("ui.csv.err.generic", _0=(str(message) if message else str(code)))

    # ------------------------------------------------------------------ selection | ZH: 构建选区
    def _build_selection(self) -> CX.Selection:
        content = str(self.content_combo.currentData() or "full_array")
        layout = str(self.layout_combo.currentData() or "wide")
        if content == "temperature":
            layout = "events"
        measures = tuple(m for m, cb in (("ohm", self.ohm_check), ("code", self.code_check),
                                         ("quality", self.quality_check), ("pressure", self.pressure_check)) if cb.isChecked())
        if not measures:
            raise CX.CsvExportError("no_measures", "select at least one data column")
        points = None
        rows = None
        cols = None
        frame_index = None
        if content == "points":
            points = CX.parse_cell_refs(self.points_edit.text(), self._rows, self._cols)
        elif content == "range":
            rows = (int(self.row_start_spin.value()) - 1, int(self.row_end_spin.value()) - 1)
            cols = (int(self.col_start_spin.value()) - 1, int(self.col_end_spin.value()) - 1)
        elif content == "frame":
            frame_index = int(self.frame_spin.value())
        if content == "frame":
            rng = CX.RangeSpec(mode="all")
        else:
            mode = str(self.range_combo.currentData() or "all")
            if mode == "time":
                start = CX.parse_time_text(self.time_start_edit.text() or "0")
                end_text = self.time_end_edit.text().strip()
                end = CX.parse_time_text(end_text) if end_text else None
                rng = CX.RangeSpec(mode="time", start_s=start, end_s=end,
                                   end_inclusive=bool(self.time_end_inclusive_check.isChecked()) or end is None)
            elif mode == "frames":
                rng = CX.RangeSpec(mode="frames", start_frame=int(self.frame_start_spin.value()),
                                   end_frame=int(self.frame_end_spin.value()))
            elif mode == "last":
                secs = float(self.last_combo.currentData() or 0.0)
                if secs <= 0:
                    secs = float(self.last_custom_spin.value())
                rng = CX.RangeSpec(mode="last", seconds=secs)
            elif mode == "duration":
                start = CX.parse_time_text(self.dur_start_edit.text() or "0")
                dur = CX.parse_time_text(self.dur_len_edit.text())
                rng = CX.RangeSpec(mode="duration", start_s=start, duration_s=dur,
                                   end_inclusive=bool(self.dur_end_inclusive_check.isChecked()))
            else:
                rng = CX.RangeSpec(mode="all")
        if content in ("frame", "temperature"):
            ext = CX.ExtractionSpec("none")
        else:
            em = str(self.extract_combo.currentData() or "none")
            if em == "every_n":
                ext = CX.ExtractionSpec("every_n", every_n=int(self.extract_n_spin.value()))
            elif em == "every_dt":
                ext = CX.ExtractionSpec("every_dt", dt_s=CX.parse_time_text(self.extract_dt_edit.text()))
            else:
                ext = CX.ExtractionSpec("none")
        cm = str(self.chunk_combo.currentData() or "auto")
        if cm == "custom":
            b = int(self.chunk_bytes_spin.value())
            f = int(self.chunk_frames_spin.value())
            sec = float(self.chunk_seconds_spin.value())
            chunks = CX.ChunkPolicy(mode="custom", custom_bytes=(b * 1024 * 1024 if b > 0 else None),
                                    custom_frames=(f if f > 0 else None), custom_seconds=(sec if sec > 0 else None))
        elif cm == "single":
            chunks = CX.ChunkPolicy(mode="single")
        else:
            chunks = CX.ChunkPolicy(mode="auto")
        return CX.Selection(content=content, layout=layout, points=points, rows=rows, cols=cols, frame_index=frame_index,
                            range=rng, extraction=ext, measures=measures,
                            include_unwrapped=bool(self.unwrapped_check.isChecked()), chunks=chunks,
                            metadata=bool(self.metadata_check.isChecked()),
                            excel_ack=bool(self.excel_check.isChecked()),
                            split_columns=bool(self.split_check.isChecked()),
                            coordinate_space=str(self.coord_combo.currentData() or "sensor"),
                            mapping=self._injected_mapping())

    def _fingerprint(self) -> str:
        return json.dumps({
            "source": self._source_serial,
            "content": self.content_combo.currentData(), "layout": self.layout_combo.currentData(),
            "coordinate_space": self.coord_combo.currentData(),
            "points": self.points_edit.text(),
            "rows": [self.row_start_spin.value(), self.row_end_spin.value()],
            "cols": [self.col_start_spin.value(), self.col_end_spin.value()],
            "frame": self.frame_spin.value(),
            "range_mode": self.range_combo.currentData(),
            "time_start": self.time_start_edit.text(), "time_end": self.time_end_edit.text(),
            "time_incl": self.time_end_inclusive_check.isChecked(),
            "frame_range": [self.frame_start_spin.value(), self.frame_end_spin.value()],
            "last": [self.last_combo.currentData(), self.last_custom_spin.value()],
            "dur": [self.dur_start_edit.text(), self.dur_len_edit.text(), self.dur_end_inclusive_check.isChecked()],
            "extract": [self.extract_combo.currentData(), self.extract_n_spin.value(), self.extract_dt_edit.text()],
            "measures": [self.ohm_check.isChecked(), self.code_check.isChecked(), self.quality_check.isChecked(),
                         self.pressure_check.isChecked(), self.unwrapped_check.isChecked()],
            "chunks": [self.chunk_combo.currentData(), self.chunk_bytes_spin.value(), self.chunk_frames_spin.value(),
                       self.chunk_seconds_spin.value()],
            "metadata": self.metadata_check.isChecked(), "split": self.split_check.isChecked(),
            "parent": self.parent_edit.text().strip(), "name": self.name_edit.text().strip(),
        }, sort_keys=True, ensure_ascii=False)

    def preview_ready(self) -> bool:
        "ZH: 当前表单选项是否已有匹配的计划/估算/预览且后台计算已结束。 EN: Whether the current form options have a matching plan/estimate/preview and background computation is idle."
        return (self._plan is not None and self._applied_sig is not None
                and self._applied_sig == self._fingerprint()
                and not (self._preview_thread is not None and self._preview_thread.is_alive()))

    # ------------------------------------------------------------------ preview worker | ZH: 后台计划/估算/预览
    def _schedule_preview(self, delay_ms: int = 220):
        if self._loading or self._exporting or self._closed:
            return
        self._preview_pending = True
        try:
            self._preview_timer.start(int(delay_ms))
        except Exception:
            pass

    def _start_preview(self):
        if self._loading or self._exporting or self._closed:
            return
        try:
            self._preview_timer.stop()
        except Exception:
            pass
        if self._preview_thread is not None and self._preview_thread.is_alive():
            self._preview_pending = True
            return
        self._preview_pending = False
        sig = self._fingerprint()
        try:
            sel = self._build_selection()
        except CX.CsvExportError as exc:
            self._plan = None
            self._estimate = None
            self._pending_target = None
            self._applied_sig = None
            self._preview_sig = sig
            self._apply_plan_error(exc)
            return
        source = self._source
        if source is None:
            self._preview_sig = sig
            self._apply_plan_error(CX.CsvExportError("empty_source", "no source selected"))
            return
        parent = self.parent_edit.text().strip()
        name = self.name_edit.text().strip()
        hooks = self._hooks
        gen = self._preview_gen + 1
        self._preview_gen = gen
        self._preview_sig = sig
        holder: dict = {}
        self._preview_holder = holder

        def work():
            try:
                plan = CX.build_plan(source, sel)
                est = CX.estimate_export(source, plan, parent if parent else None, hooks=hooks)
                target = CX.validate_target(parent, name, source=source, hooks=hooks)
                preview = CX.build_preview(source, plan, max_rows=6)
                holder["plan"] = plan
                holder["estimate"] = est
                holder["target"] = target
                holder["preview"] = preview
                holder["sel"] = sel
            except CX.CsvExportError as exc:
                holder["error"] = exc
            except Exception as exc:
                holder["error"] = CX.CsvExportError("internal_error", f"{type(exc).__name__}: {exc}")

        self._preview_source = source
        th = threading.Thread(target=work, name="csv-export-preview", daemon=True)
        self._preview_thread = th
        th.start()
        try:
            self._preview_poll_timer.start(50)
        except Exception:
            pass
    
    def _poll_preview(self):
        th = self._preview_thread
        if th is not None and th.is_alive():
            return
        self._preview_poll_timer.stop()
        self._preview_thread = None
        self._flush_retired()
        if self._closed or self._exporting:
            return
        holder = self._preview_holder
        if self._preview_gen != self._preview_gen:
            return
        if self._preview_pending or self._preview_sig != self._fingerprint():
            self._preview_pending = False
            self._start_preview()
            return
        if "error" in holder:
            self._plan = None
            self._estimate = None
            self._pending_target = None
            self._applied_sig = None
            self._apply_plan_error(holder["error"])
            return
        if "plan" not in holder:
            return
        self._plan = holder["plan"]
        self._estimate = holder["estimate"]
        self._pending_target = holder["target"]
        self._last_preview = holder["preview"]
        self._last_sel = holder["sel"]
        self._applied_sig = self._preview_sig
        self._apply_plan_success()

    def _apply_plan_error(self, exc: CX.CsvExportError):
        text = self._error_text(exc.code, exc.message)
        self._apply_plan_error_text(text)
        self._set_status(text)
        self._update_export_enabled()

    def _apply_plan_error_text(self, text: str):
        self._last_error_text = text
        self.plan_info_label.setText(text)
        self.estimate_label.setText("")
        self.warn_label.setText("")
        self.preview.setPlainText("")
        self.target_label.setText("")
        self.target_status_label.setText("")
        self.suggest_btn.setVisible(False)
        self.excel_warn_label.setVisible(False)
        self.excel_check.setVisible(False)
        self._update_export_enabled()

    def _apply_plan_success(self):
        plan = self._plan
        est = self._estimate
        if plan is None:
            return
        self._last_error_text = ""
        rr = plan.range_resolved
        lines = []
        covered = _fmt_seconds(rr.get("covered_duration_s"))
        if plan.content == "temperature":
            lines.append(_tr("ui.csv.plan.temp_hits", _0=plan.output_frames, _1=rr.get("hit_entries"), _2=covered))
        elif plan.sampled:
            lines.append(_tr("ui.csv.plan.hits_sampled", _0=plan.output_frames, _1=plan.range_hit_frames, _2=covered,
                             _3=rr.get("first_frame_index"), _4=rr.get("last_frame_index")))
        else:
            lines.append(_tr("ui.csv.plan.hits", _0=plan.output_frames, _1=covered,
                             _3=rr.get("first_frame_index"), _4=rr.get("last_frame_index")) if False else
                         _tr("ui.csv.plan.hits", _0=plan.output_frames, _1=covered, _2=rr.get("first_frame_index"), _3=rr.get("last_frame_index")))
        formula_kind = plan.row_formula.get("kind", "wide")
        if formula_kind == "wide":
            formula = _tr("ui.csv.plan.formula_wide", _0=plan.output_frames, _1=plan.data_rows)
        elif formula_kind == "long":
            formula = _tr("ui.csv.plan.formula_long", _0=plan.output_frames, _1=len(plan.points), _2=plan.data_rows)
        elif formula_kind == "matrix":
            formula = _tr("ui.csv.plan.formula_matrix", _0=plan.output_frames, _1=int(plan.row_formula.get("rows_per_frame") or 0), _2=plan.data_rows)
        else:
            formula = _tr("ui.csv.plan.formula_temp", _0=rr.get("hit_entries"), _1=plan.data_rows)
        lines.append(_tr("ui.csv.plan.shape", _0=plan.column_count, _1=plan.table_count, _2=formula, _3=plan.data_rows))
        lines.append(_tr("ui.csv.plan.experiment", _0=_fmt_seconds(rr.get("experiment_duration_s")), _1=rr.get("frames_total")))
        if plan.sampled:
            lines.append(_tr("ui.csv.plan.sampled_note", _0=plan.extraction.get("label") or "sampled, not averaged"))
        self.plan_info_label.setText("\n".join(lines))
        # warnings | ZH: 警告
        warn_lines = []
        for w in plan.warnings:
            code = str(w.get("code") or "")
            if code in ("excel_row_limit", "excel_column_limit"):
                continue
            key = "ui.csv.warn." + code
            if code == "seq_gaps":
                warn_lines.append(_tr(key, _0=w.get("seq_gaps"), _1=w.get("missing_frames_est")))
            elif code == "identical_timestamps":
                warn_lines.append(_tr(key, _0=w.get("count")))
            elif code == "wide_columns_split":
                warn_lines.append(_tr(key, _0=w.get("tables"), _1=w.get("split_by")))
            elif _has_key(key):
                warn_lines.append(_tr(key))
            else:
                warn_lines.append(str(w.get("detail") or code))
        if est is not None and est.get("free_bytes") is not None and not est.get("sufficient", True):
            warn_lines.append(_tr("ui.csv.estimate.insufficient", _0=_fmt_bytes(est.get("required_bytes")), _1=_fmt_bytes(est.get("free_bytes"))))
        self.warn_label.setText("\n".join(_tr("ui.csv.warn.prefix") + x if x else "" for x in warn_lines if x))
        # estimate | ZH: 估算
        self._apply_estimate(est)
        # source summary now has effective frames | ZH: 来源摘要刷新
        if rr.get("frames_total"):
            ft = int(rr["frames_total"])
            if ft > self._quick_frames:
                self._quick_frames = ft
                max_frame = max(0, ft - 1)
                for sp in (self.frame_spin, self.frame_start_spin, self.frame_end_spin):
                    sp.setRange(0, max_frame)
        self._refresh_source_summary()
        # excel warnings | ZH: Excel 提醒与确认
        any_excel = bool(plan.excel.get("any_warning"))
        if any_excel:
            parts = []
            if plan.excel.get("row_warning"):
                parts.append(_tr("ui.csv.excel.row", _0=_tr("ui.csv.excel.row_limit"), _1=plan.excel.get("max_table_columns")))
            if plan.excel.get("column_warning"):
                parts.append(_tr("ui.csv.excel.col", _0=plan.excel.get("column_limit"), _1=plan.excel.get("max_table_columns")))
            self.excel_warn_label.setText(" ".join(parts))
            self.excel_check.setText(_tr("ui.csv.excel.ack"))
            self.excel_check.blockSignals(True)
            self.excel_check.setChecked(False)
            self.excel_check.blockSignals(False)
            self.excel_warn_label.setVisible(True)
            self.excel_check.setVisible(True)
        else:
            self.excel_warn_label.setVisible(False)
            self.excel_check.setVisible(False)
            self.excel_check.blockSignals(True)
            self.excel_check.setChecked(False)
            self.excel_check.blockSignals(False)
        self._apply_target(self._pending_target)
        self._apply_preview(self._last_preview)
        self._set_status(self._tr_status("ready"))
        self._update_export_enabled()

    def _apply_estimate(self, est):
        if not est:
            self.estimate_label.setText("")
            return
        self.estimate_label.setText(_tr(
            "ui.csv.estimate.body",
            _0=_fmt_bytes(est.get("estimated_bytes")), _1=_fmt_bytes(est.get("estimated_bytes_low")),
            _2=_fmt_bytes(est.get("estimated_bytes_high")), _3=_fmt_bytes(est.get("estimated_data_bytes")),
            _4=_fmt_bytes(est.get("estimated_header_bytes")), _5=_fmt_bytes(est.get("estimated_metadata_bytes")),
            _6=est.get("estimated_chunks"), _7=est.get("estimated_tables"), _8=est.get("estimated_data_rows"),
            _9=est.get("samples"),
        ) + "\n" + _tr(
            "ui.csv.estimate.space", _0=_fmt_bytes(est.get("free_bytes")) if est.get("free_bytes") is not None else "—",
            _1=_fmt_bytes(est.get("required_bytes")), _2=_fmt_bytes(est.get("peak_temp_bytes")),
            _3=int(round(float(est.get("margin_ratio", 0.1)) * 100)),
        ))

    def _apply_target(self, target):
        if not target:
            self.target_label.setText("")
            self.target_status_label.setText("")
            self.suggest_btn.setVisible(False)
            return
        if target.get("ok"):
            self._last_suggested = ""
            self.suggest_btn.setVisible(False)
            est = self._estimate or {}
            multi = bool(int(est.get("estimated_chunks") or 1) > 1 or int(est.get("estimated_tables") or 1) > 1)
            if multi:
                self.target_label.setText(_tr("ui.csv.loc.target_multi", _0=target.get("target_dir")))
            elif self.metadata_check.isChecked():
                self.target_label.setText(_tr("ui.csv.loc.target_single", _0=target.get("target_csv"), _1=target.get("target_meta")))
            else:
                self.target_label.setText(_tr("ui.csv.loc.target_single_nometa", _0=target.get("target_csv")))
            self.target_status_label.setText(_tr("ui.csv.loc.target_note"))
        else:
            msg = self._error_text(target.get("code", ""), target.get("message", ""))
            suggested = str(target.get("suggested_name") or "")
            self._last_suggested = suggested
            self.target_label.setText(_tr("ui.csv.loc.target_preview_na"))
            self.target_status_label.setText(msg + (" · " + _tr("ui.csv.loc.suggest", _0=suggested) if suggested else ""))
            self.suggest_btn.setVisible(bool(suggested))

    def _apply_preview(self, rows):
        if not rows:
            self.preview.setPlainText("")
            return
        lines = []
        max_cells = 14
        clipped = False
        for ri, row in enumerate(rows):
            cells = list(row)
            if len(cells) > max_cells:
                clipped = True
                line = ",".join(cells[:max_cells]) + " …"
            else:
                line = ",".join(cells)
            lines.append(line)
        if clipped:
            lines.append(_tr("ui.csv.preview.clipped", _0=max_cells))
        if len(rows) == 1:
            lines.append(_tr("ui.csv.preview.no_rows"))
        self.preview.setPlainText("\n".join(lines))

    def _update_export_enabled(self):
        ok = bool(self._source is not None and self._plan is not None and self._pending_target is not None
                  and self._pending_target.get("ok") and self._applied_sig == self._fingerprint()
                  and not self._exporting and not (self._preview_thread is not None and self._preview_thread.is_alive()))
        if ok and self._plan is not None and self._plan.excel.get("any_warning") and not self.excel_check.isChecked():
            ok = False
        if ok and self._estimate is not None:
            free = self._estimate.get("free_bytes")
            if free is not None and int(self._estimate.get("required_bytes") or 0) > int(free):
                ok = False
        self.export_btn.setEnabled(bool(ok))

    # ------------------------------------------------------------------ export flow | ZH: 导出流程
    def _on_export_clicked(self):
        self._start_export()

    def _start_export(self) -> bool:
        if self._exporting:
            return False
        if not self.preview_ready() or self._plan is None or self._last_sel is None:
            self._set_status(self._tr_status("calculating"))
            self._preview_pending = True
            if self._preview_thread is None or not self._preview_thread.is_alive():
                self._start_preview()
            return False
        sel = self._last_sel
        plan = self._plan
        est = self._estimate
        parent = self.parent_edit.text().strip()
        name = self.name_edit.text().strip()
        if self._source is None:
            self._set_status(self._tr_status("no_source"))
            return False
        if plan.excel.get("any_warning") and not self.excel_check.isChecked():
            self._set_status(self._tr_status("need_excel_ack"))
            return False
        if est is not None:
            free = est.get("free_bytes")
            if free is not None and int(est.get("required_bytes") or 0) > int(free):
                self._set_status(self._tr_status("not_enough_space"))
                return False
        target = CX.validate_target(parent, name, source=self._source, hooks=self._hooks)
        if not target.get("ok"):
            self._pending_target = target
            self._apply_target(target)
            self._set_status(self._error_text(target.get("code", ""), target.get("message", "")))
            self._update_export_enabled()
            return False
        self._pending_target = target
        sel.excel_ack = bool(self.excel_check.isChecked())
        job = CX.ExportJob(self._source, sel, parent, name, plan=plan, estimate=est,
                           hooks=self._hooks, close_source=False)
        self._job = job
        self._result = None
        self._export_done = False
        self._close_blocked_notice = False
        self._exporting = True
        self._set_exporting_ui(True)
        self._set_status(self._tr_status("exporting"))
        self.progress_bar.setRange(0, max(1, int(plan.output_frames)))
        self.progress_bar.setValue(0)
        self.progress_label.setText(_tr("ui.csv.progress.started", _0=int(plan.output_frames), _1=int(plan.data_rows), _2=_fmt_bytes(est.get("estimated_bytes")) if est else "—"))
        self.progress_meta_label.setText(_tr("ui.csv.progress.starting"))
        job.start()
        self._job_timer.start(100)
        return True

    def _set_exporting_ui(self, exporting: bool):
        self.body.setEnabled(not exporting)
        self.close_btn.setEnabled(not exporting)
        self.cancel_btn.setVisible(bool(exporting))
        self.cancel_btn.setEnabled(bool(exporting))
        self.progress_widget.setVisible(bool(exporting) or self._result is not None)
        self.open_folder_btn.setVisible(bool(self._result is not None and self._result.ok))
        if exporting:
            self.export_btn.setEnabled(False)
            self.result_label.setVisible(False)
        else:
            self.export_btn.setEnabled(False)

    def _poll_job(self):
        job = self._job
        if job is None:
            self._job_timer.stop()
            return
        snap = job.snapshot()
        self._render_progress(snap)
        if not job.is_running() and job.result is not None:
            self._job_timer.stop()
            if not self._export_done:
                self._export_done = True
                self._finish_export(job.result)

    def _render_progress(self, snap: dict):
        total = int(snap.get("frames_total") or 0)
        done = int(snap.get("frames_done") or 0)
        if total > 0:
            try:
                self.progress_bar.setRange(0, total)
                self.progress_bar.setValue(min(total, done))
            except Exception:
                pass
        units_key = "ui.csv.progress.units_events" if snap.get("units_kind") == "entries" else "ui.csv.progress.units_frames"
        units = _tr(units_key)
        chunk_done = snap.get("chunks_done")
        chunk_total = snap.get("chunks_total_estimate")
        current_chunk = snap.get("current_chunk")
        if chunk_total:
            chunk_txt = _tr("ui.csv.progress.chunk_of", _0=current_chunk if current_chunk is not None else chunk_done, _1=chunk_total)
        else:
            chunk_txt = _tr("ui.csv.progress.chunk_plain", _0=current_chunk if current_chunk is not None else chunk_done)
        bytes_txt = _fmt_bytes(snap.get("bytes_written"))
        est_txt = _fmt_bytes(snap.get("bytes_total_estimate")) if snap.get("bytes_total_estimate") else "—"
        self.progress_label.setText(_tr(
            "ui.csv.progress.line",
            _0=units, _1=done, _2=total, _3=int(snap.get("data_rows_done") or 0), _4=int(snap.get("data_rows_total") or 0),
            _5=bytes_txt, _6=est_txt, _7=chunk_txt,
        ))
        speed = snap.get("speed_frames_per_s")
        speed_txt = "—"
        if speed is not None:
            speed_txt = _tr("ui.csv.progress.speed_fmt", _0=f"{float(speed):.0f}", _1=_fmt_bytes(snap.get("speed_bytes_per_s")))
        eta = snap.get("eta_s")
        phase = str(snap.get("phase") or "exporting")
        if eta is not None:
            eta_txt = _fmt_seconds(eta)
        elif phase in ("preparing", "exporting"):
            eta_txt = _tr("ui.csv.progress.eta_estimating")
        else:
            eta_txt = "—"
        self.progress_meta_label.setText(_tr(
            "ui.csv.progress.meta", _0=speed_txt, _1=eta_txt, _2=_fmt_seconds(snap.get("elapsed_s")),
        ))
        if phase == "committing":
            self._set_status(self._tr_status("committing"))
        elif phase in ("preparing", "exporting") and self._exporting:
            if not getattr(self, "_close_blocked_notice", False):
                self._set_status(self._tr_status("exporting"))

    def _finish_export(self, res: CX.ExportResult):
        self._exporting = False
        self._job = None
        self._result = res
        self._result_done = True
        self._close_blocked_notice = False
        try:
            self._job_timer.stop()
        except Exception:
            pass
        self._set_exporting_ui(False)
        self.cancel_btn.setVisible(False)
        self.progress_widget.setVisible(True)
        if res.ok:
            try:
                self.progress_bar.setRange(0, max(1, int(res.frames_exported or 0)))
                self.progress_bar.setValue(max(1, int(res.frames_exported or 0)))
            except Exception:
                pass
            self.progress_label.setText(_tr(
                "ui.csv.progress.final", _0=int(res.frames_exported), _1=int(res.data_rows),
                _2=res.files_count, _3=_fmt_bytes(res.total_bytes), _4=_fmt_seconds(res.elapsed_s),
            ))
            self.progress_meta_label.setText("")
            self._remember_location(res)
            self._notify_host_exported(res)
            self._set_status(self._tr_status("exported"))
            # target now exists; require a fresh preview before another export | ZH: 成功后目标已存在，再次导出需重新校验
            self._applied_sig = None
        elif res.cancelled or res.code == "cancelled":
            self.progress_label.setText(_tr("ui.csv.progress.cancelled", _0=int(res.frames_exported or 0)))
            self.progress_meta_label.setText(_fmt_seconds(res.elapsed_s))
            self._set_status(self._tr_status("cancelled"))
            self._schedule_preview(250)
        else:
            self.progress_label.setText(_tr("ui.csv.progress.failed", _0=int(res.frames_exported or 0)))
            self.progress_meta_label.setText(_fmt_seconds(res.elapsed_s))
            self._set_status(self._tr_status("failed"))
            self._schedule_preview(250)
        self._refresh_result_text()
        self._update_export_enabled()

    def _remember_location(self, res: CX.ExportResult):
        if self.settings is None or not getattr(res, "ok", False):
            return
        remember = bool(self.remember_check.isChecked())
        _settings_set(self.settings, SETTINGS_REMEMBER, "1" if remember else "0")
        if remember and getattr(res, "target_dir", ""):
            _settings_set(self.settings, SETTINGS_LAST_DIR, str(res.target_dir))

    def _notify_host_exported(self, res: CX.ExportResult):
        fn = getattr(self.host, "on_csv_exported", None)
        if callable(fn):
            try:
                fn(res)
            except Exception:
                pass

    def _result_text(self, res: CX.ExportResult) -> str:
        if res.ok:
            path = str(Path(res.csv_paths[0]).parent) if (res.mode == "directory" and res.csv_paths) else (res.csv_paths[0] if res.csv_paths else res.target_dir)
            if res.mode == "directory":
                path = str(Path(res.csv_paths[0]).parent) if res.csv_paths else res.target_dir
            text = _tr("ui.csv.result.ok", _0=int(res.frames_exported), _1=int(res.data_rows), _2=int(res.files_count),
                       _3=_fmt_seconds(res.elapsed_s), _4=path)
            if res.warnings:
                text += "\n" + _tr("ui.csv.result.warn_suffix", _0=len(res.warnings))
            return text
        if res.cancelled or res.code == "cancelled":
            return _tr("ui.csv.result.cancelled", _0=int(res.frames_exported or 0))
        return _tr("ui.csv.result.failed", _0=self._error_text(res.code, res.message))

    def _refresh_result_text(self):
        if self._result is None:
            self.result_label.setVisible(False)
            self.open_folder_btn.setVisible(False)
            return
        self.result_label.setText(self._result_text(self._result))
        self.result_label.setVisible(True)
        self.open_folder_btn.setVisible(bool(self._result.ok))
        if self._result.ok:
            self._apply_progress_final(self._result)

    def _apply_progress_final(self, res: CX.ExportResult):
        try:
            if self._job is None and not self._exporting:
                self.progress_label.setText(_tr(
                    "ui.csv.progress.final", _0=int(res.frames_exported), _1=int(res.data_rows),
                    _2=res.files_count, _3=_fmt_bytes(res.total_bytes), _4=_fmt_seconds(res.elapsed_s),
                ))
                self.progress_meta_label.setText("")
        except Exception:
            pass

    def _open_folder(self):
        res = self._result
        if res is None:
            return False
        if res.csv_paths:
            folder = str(Path(res.csv_paths[0]).parent)
        else:
            folder = str(res.target_dir)
        opener = self._opener or self._hooks.open_folder
        if opener is None:
            host_opener = getattr(self.host, "open_folder", None)
            if callable(host_opener):
                opener = host_opener
        if opener is not None:
            try:
                return bool(opener(folder))
            except Exception:
                return False
        try:
            return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
        except Exception:
            return False

    def cancel_export(self):
        "ZH: 请求取消正在进行的导出（逐帧检查，清理本次临时文件，不产生半份成功文件）。 EN: Request cancellation of the running export (checked per frame, cleans task temp files, never leaves a partial success)."
        job = self._job
        if job is None or not self._exporting:
            return False
        job.cancel()
        self.cancel_btn.setEnabled(False)
        self._set_status(self._tr_status("cancelling"))
        self.progress_meta_label.setText(self._tr_status("cancelling"))
        return True

    def cancel_and_wait(self, timeout: float = 5.0):
        "ZH: 取消并等待后台线程结束（退出/更新交接前调用）。 EN: Cancel and wait for the worker to finish (call before exit/update handoff)."
        job = self._job
        if job is None:
            return self._result
        job.cancel()
        job.join(timeout)
        res = job.result
        if res is not None and self._exporting:
            self._export_done = True
            self._finish_export(res)
        return res

    def is_exporting(self) -> bool:
        "ZH: 是否有后台导出仍在运行（主窗口退出/更新守卫使用）。 EN: Whether a background export is still running (for main-window exit/update guards)."
        return bool(self._exporting or (self._job is not None and self._job.is_running()))

    def current_source(self):
        return self._source

    def source_choice(self):
        return self._source_choice

    def current_plan(self):
        return self._plan

    def current_estimate(self):
        return self._estimate

    def current_result(self):
        return self._result

    def current_job(self):
        "ZH: 当前后台导出任务（供主窗口在底部进度区接入或退出守卫检查）。 EN: Current background export job (for optional main-window bottom progress integration or exit guards)."
        return self._job

    def current_progress(self) -> dict:
        "ZH: 当前/最近进度快照（线程安全浅拷贝）；未导出时返回 idle 快照。 EN: Current/latest progress snapshot (thread-safe shallow copy); idle snapshot when not exporting."
        job = self._job
        if job is not None:
            return job.snapshot()
        snap = {"phase": "done" if (self._result is not None and self._result.ok) else ("cancelled" if (self._result is not None and self._result.cancelled) else ("failed" if self._result is not None else "idle")),
                "frames_done": 0, "frames_total": 0, "bytes_written": 0, "chunks_done": 0, "eta_s": None,
                "speed_frames_per_s": None, "elapsed_s": 0.0, "message": ""}
        if self._result is not None:
            snap.update({"frames_done": int(self._result.frames_exported), "frames_total": int(self._result.frames_exported),
                         "bytes_written": int(self._result.bytes_written), "elapsed_s": float(self._result.elapsed_s),
                         "message": self._result.message or self._result.code})
        return snap

    def source_choices(self) -> list:
        return list(self._choices)

    def wait_preview(self, timeout: float = 8.0) -> bool:
        "ZH: 处理事件直到当前选项预览就绪（测试/同步嵌入用）。 EN: Process events until the preview for current options is ready (tests/synchronous embedding)."
        end = time.monotonic() + float(timeout)
        app = QApplication.instance()
        while time.monotonic() < end:
            if app is not None:
                app.processEvents()
            if self.preview_ready():
                return True
            if (not self._preview_pending and self._preview_thread is None and self._last_error_text
                    and self._plan is None):
                return False
            time.sleep(0.01)
        if app is not None:
            app.processEvents()
        return self.preview_ready()

    # ------------------------------------------------------------------ lifecycle | ZH: 生命周期
    def retranslate(self) -> None:
        "ZH: 语言切换后刷新界面文案（主窗口调用）。 EN: Refresh texts after a language switch (called by the main window)."
        self._retranslate()

    def _shutdown(self):
        if self._closed:
            return
        self._closed = True
        for tm in (getattr(self, "_preview_timer", None), getattr(self, "_preview_poll_timer", None), getattr(self, "_job_timer", None)):
            try:
                if tm is not None:
                    tm.stop()
            except Exception:
                pass
        th = self._preview_thread
        if th is not None and th.is_alive():
            try:
                th.join(timeout=1.0)
            except Exception:
                pass
        self._flush_retired()
        self._close_source(self._source)
        self._source = None
        try:
            _ACTIVE_DIALOGS.discard(self)
        except Exception:
            pass

    def closeEvent(self, event):
        if self._exporting or (self._job is not None and self._job.is_running()):
            event.ignore()
            self._close_blocked_notice = True
            self._set_status(self._tr_status("close_blocked"))
            return
        self._shutdown()
        try:
            if getattr(self.host, "_csv_export_dialog", None) is self:
                self.host._csv_export_dialog = None
        except Exception:
            pass
        super().closeEvent(event)

    def reject(self):
        if self._exporting or (self._job is not None and self._job.is_running()):
            self._close_blocked_notice = True
            self._set_status(self._tr_status("close_blocked"))
            return
        self._shutdown()
        super().reject()


# ---------------------------------------------------------------------------
# Module helpers | ZH: 模块级助手
# ---------------------------------------------------------------------------
def _has_key(key: str) -> bool:
    "ZH: 检查 i18n 词条是否存在（缺译返回 [key]）。 EN: Check whether an i18n key exists (missing returns [key])."
    try:
        text = str(_tr(key))
        return not (text.startswith("[") and text.endswith("]"))
    except Exception:
        return False


def open_csv_export_dialog(host, parent=None, *, prefill: Optional[dict] = None, sources=None,
                           hooks: Optional[CX.ExportHooks] = None, opener=None, settings=None):
    """ZH: 主窗口入口：打开/复用非模态导出向导。prefill 可指定 source_key/content/points/frame_index/range 等（热图“…”预填当前帧、趋势预填选点）。
    EN: Main-window entry: open/reuse the modeless export wizard. prefill may set source_key/content/
    points/frame_index/range etc. (heat “…” pre-fills the current frame, trend pre-fills selected points)."""
    existing = None
    try:
        existing = getattr(host, "_csv_export_dialog", None)
    except Exception:
        existing = None
    try:
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return existing
    except Exception:
        pass
    dlg = CsvExportDialog(host, parent=parent, prefill=prefill, sources=sources, hooks=hooks,
                          opener=opener, settings=settings)
    try:
        host._csv_export_dialog = dlg
    except Exception:
        pass
    dlg.show()
    try:
        dlg.raise_()
        dlg.activateWindow()
    except Exception:
        pass
    return dlg


def active_csv_export_dialogs() -> list:
    "ZH: 当前存活的导出向导列表。 EN: Currently alive export wizard dialogs."
    return list(_ACTIVE_DIALOGS)


def cancel_all_csv_exports(timeout: float = 5.0) -> list:
    """ZH: 取消所有正在进行的导出并等待清理（主窗口退出/更新交接前调用）；返回各任务结果列表。
    EN: Cancel all running exports and wait for cleanup (call before main-window exit/update handoff); returns result list."""
    results = []
    for dlg in list(_ACTIVE_DIALOGS):
        try:
            if dlg.is_exporting():
                results.append(dlg.cancel_and_wait(timeout))
        except Exception:
            continue
    return results


def any_csv_export_running() -> bool:
    "ZH: 是否仍有导出在运行（退出/更新守卫）。 EN: Whether any export is still running (exit/update guard)."
    for dlg in list(_ACTIVE_DIALOGS):
        try:
            if dlg.is_exporting():
                return True
        except Exception:
            continue
    return False


__all__ = [
    "SETTINGS_DEFAULT_DIR", "SETTINGS_REMEMBER", "SETTINGS_LAST_DIR", "DOCUMENTS_HOOK_ENV",
    "SourceChoice", "CsvExportDialog", "open_csv_export_dialog", "discover_sources",
    "csv_export_available", "capture_current_frame", "default_documents_dir", "resolve_start_dir",
    "active_csv_export_dialogs", "cancel_all_csv_exports", "any_csv_export_running",
]
