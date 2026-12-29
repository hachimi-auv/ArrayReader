"""ZH: 传感器库工作台组件（可独立嵌入，也可放进“标定 → 传感器库”页）：
    - BoardTarget / LibraryHost：与主窗口/Engine 解耦的显式适配器；默认不静默绑定。
    - LibraryController：应用/解绑/保存/冲突处置/引用保护/导入导出等动作。
    - CurrentBindingCard：当前绑定卡片（当前绑定、上次使用确认沿用、解除绑定、另存当前曲线）。
    - SensorLibraryView：库管理页（宽屏左列表右详情；窄屏列表→详情→返回；搜索缓存/收藏/最近；
      导入预览命名保存、保存并应用、版本选择、新修订、导出、归档/删除确认、单电阻预估、对数显示）。
    - SensorLibraryPanel：卡片 + 库管理页的组合，便于直接嵌入现有标定页。

EN: Sensor-library workbench components (embed independently or inside Calibration -> Sensor Library):
    - BoardTarget / LibraryHost: explicit adapter decoupled from MainWindow/Engine; never binds silently.
    - LibraryController: apply/unbind/save/conflict handling/reference protection/import-export actions.
    - CurrentBindingCard: current binding, explicit last-used confirmation, unbind, save bound curve.
    - SensorLibraryView: library page (wide: list + detail; narrow: list -> detail -> back; cached search,
      favorites, recent; import preview/name/save, save-and-apply, version select, new revision, export,
      archive/delete confirmation, single-resistance estimate, log display without changing calculation).
    - SensorLibraryPanel: card + library page for direct embedding in the existing calibration page.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ..i18n import tr as _tr
from .. import calibration as calib
from .. import sensor_library as sl
from ..sensor_library import (
    BindingRef, CurveImportCheck, Device, DeviceConflictError, DeviceNotFoundError,
    ImportOutcome, ImportPreview, ImportResolutionError, LibraryWriteError, Revision,
    SensorLibrary, SensorLibraryError, ValidationError,
)

NARROW_BREAKPOINT = 760
MAX_PREVIEW_ROWS = 500
EXAMPLE_POINTS = [(150000.0, 0.0), (30000.0, 200.0), (8000.0, 600.0), (3000.0, 900.0)]
ESTIMATE_DEFAULT_OHM = 10000.0


# --------------------------------------------------------------------------- helpers | ZH: 小工具
def _method_label(method) -> str:
    return _tr("msg.5432da4115c8") if str(method) == "pchip" else _tr("msg.0198949a9ce5")


def _short_apply_error(message) -> str:
    "ZH: 去掉重复的“应用失败：”前缀，供“已保存但应用失败”消息使用。 EN: Strip a duplicated Apply failed prefix for the saved-but-apply-failed message."
    text = str(message or "").strip()
    prefix = _tr("ui.sensor_lib.apply_failed", _0="").strip()
    if prefix and text.startswith(prefix):
        text = text[len(prefix):].strip()
    return text or _tr("ui.sensor_lib.apply_unknown_error")


def _display_time(value) -> str:
    text = str(value or "").strip()
    if not text:
        return "—"
    return text.replace("T", " ").rstrip("Z")


def _fmt_num(value, digits: int = 3) -> str:
    try:
        f = float(value)
    except Exception:
        return "—"
    if not math.isfinite(f):
        return "—"
    text = f"{f:.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _format_range(lo, hi, unit: str, digits: int = 3) -> str:
    return f"{_fmt_num(lo, digits)}–{_fmt_num(hi, digits)} {unit}"


def parse_array_text(text: str) -> tuple[int | None, int | None]:
    "ZH: 解析可选阵列尺寸（行×列）；空返回 (None, None)。 EN: Parse optional array size (rows x cols); empty returns (None, None)."
    s = str(text or "").strip()
    if not s:
        return None, None
    m = re.match(r"^(\d+)\s*[xX×*]\s*(\d+)$", s)
    if not m:
        raise ValueError(_tr("ui.sensor_lib.field_array_invalid"))
    return int(m.group(1)), int(m.group(2))


def array_text(rows, cols) -> str:
    if rows and cols:
        return f"{int(rows)} × {int(cols)}"
    return ""


def parse_tags_text(text: str) -> list[str]:
    parts = re.split(r"[,，;；]+", str(text or ""))
    out: list[str] = []
    for part in parts:
        item = part.strip()
        if item and item not in out:
            out.append(item)
    return out


def parse_points_text(text: str) -> list[tuple[float, float]]:
    "ZH: 解析修订点文本：每行“电阻 Ω, 压力 kPa”。 EN: Parse revision points text: one resistance Ω, pressure kPa pair per line."
    pts: list[tuple[float, float]] = []
    for lineno, line in enumerate(str(text or "").splitlines(), start=1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = re.split(r"[,，;\t ]+", s)
        if len(parts) < 2:
            raise ValueError(_tr("ui.sensor_lib.new_revision_bad_points", _0=lineno))
        try:
            r = float(parts[0]); p = float(parts[1])
        except (TypeError, ValueError):
            raise ValueError(_tr("ui.sensor_lib.new_revision_bad_points", _0=lineno))
        if not (math.isfinite(r) and math.isfinite(p)):
            raise ValueError(_tr("ui.sensor_lib.new_revision_bad_points", _0=lineno))
        pts.append((r, p))
    return pts


def points_to_text(points) -> str:
    return "\n".join(f"{float(r):g}, {float(p):g}" for r, p in points)


def _populate_points_table(table: QTableWidget, points, *, limit: int | None = None) -> None:
    rows = list(points or [])
    shown = rows[:limit] if limit else rows
    table.setRowCount(len(shown))
    table.setColumnCount(3)
    table.setHorizontalHeaderLabels([
        _tr("ui.sensor_lib.points_table_r"), _tr("ui.sensor_lib.points_table_p"),
        _tr("ui.sensor_lib.points_table_g"),
    ])
    for i, (r, p) in enumerate(shown):
        for j, value in enumerate((f"{float(r):.6g}", f"{float(p):.6g}", f"{(1.0 / float(r)):.6g}" if float(r) > 0 else "—")):
            item = QTableWidgetItem(value)
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            if j == 0:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(i, j, item)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.setMinimumHeight(96)
    table.setMaximumHeight(170)


def _curve_from_snapshot(snapshot: Mapping) -> calib.Curve:
    "ZH: 旧快照点已是 Ω/kPa；只把单位标签当作原始输入元数据。 EN: Old snapshot points are already Ω/kPa; unit labels are metadata only."
    in_r = str(snapshot.get("input_unit_r") or snapshot.get("unit_r") or "Ω")
    in_p = str(snapshot.get("input_unit_p") or snapshot.get("unit_p") or "kPa")
    return calib.Curve(
        sensor_id=str(snapshot.get("calibration_id") or snapshot.get("sensor_id") or ""),
        version=str(snapshot.get("version") or "v1"),
        source=sl._basename(snapshot.get("source") or snapshot.get("source_name") or ""),
        unit_r=in_r, unit_p=in_p,
        direction=str(snapshot.get("direction") or "未标注"),
        points=[(float(r), float(p)) for r, p in (snapshot.get("points") or [])],
        created=str(snapshot.get("created") or snapshot.get("created_utc") or ""),
        notes=str(snapshot.get("notes") or ""),
    )


# --------------------------------------------------------------------------- host adapter | ZH: 主窗口适配
@dataclass
class BoardTarget:
    """ZH: 一块可应用/解绑的读出板快照（由宿主导出；不含主键语义）。 EN: Snapshot of one readout board (provided by the host; not a library key)."""
    key: str = ""
    label: str = ""
    short_uid: str = ""
    model: str = ""
    uid: str = ""
    simulated: bool = False
    trusted: bool = True
    session_key: str = ""
    token: str = ""
    rows: int | None = None
    cols: int | None = None
    locked_reason: str = ""
    binding: dict | None = None
    connected: bool = True

    def scope(self) -> str:
        return sl.board_scope(self.model, self.uid, simulated=self.simulated,
                              trusted=self.trusted, session_key=self.session_key or self.key)

    def short_label(self) -> str:
        tail = self.short_uid or (self.uid[-4:] if self.uid else "")
        base = self.label or self.key
        if tail and tail.casefold() not in base.casefold():
            base = base + " / " + tail
        return base

    def display_label(self) -> str:
        return self.short_label()


def _coerce_target(raw) -> BoardTarget | None:
    if isinstance(raw, BoardTarget):
        raw = BoardTarget(**{k: getattr(raw, k) for k in BoardTarget.__dataclass_fields__})
    elif isinstance(raw, Mapping):
        def pick(*names):
            for name in names:
                if name in raw and raw[name] is not None:
                    return raw[name]
            return None
        rows = pick("rows", "array_rows")
        cols = pick("cols", "array_cols")
        try:
            rows = int(rows) if rows not in (None, "") else None
            cols = int(cols) if cols not in (None, "") else None
        except (TypeError, ValueError):
            rows = cols = None
        binding = pick("binding")
        raw = BoardTarget(
            key=str(pick("key", "board_key") or ""),
            label=str(pick("label", "name", "board_label") or ""),
            short_uid=str(pick("short_uid") or ""),
            model=str(pick("model", "board_model") or ""),
            uid=str(pick("uid", "uid_hex", "board_uid") or ""),
            simulated=bool(pick("simulated")),
            trusted=bool(pick("trusted", "trusted_identity")) if pick("trusted", "trusted_identity") is not None else True,
            session_key=str(pick("session_key", "session") or ""),
            token=str(pick("token", "connection_token") or ""),
            rows=rows, cols=cols,
            locked_reason=str(pick("locked_reason", "lock_reason") or ""),
            binding=dict(binding) if isinstance(binding, Mapping) else None,
            connected=bool(pick("connected")) if pick("connected") is not None else True,
        )
    else:
        return None
    if not raw.key:
        return None
    if not raw.label:
        raw.label = raw.key
    return raw


class LibraryHost:
    """ZH: 与主窗口/Engine 的显式适配器；可继承或直接传回调。构造时未接线则无板卡、不执行应用。
    EN: Explicit adapter to MainWindow/Engine; subclass or pass callbacks. Without wiring it exposes no boards and never applies.
    """

    def __init__(self, *, targets_provider: Callable | None = None,
                 active_key_provider: Callable | None = None,
                 apply_callback: Callable | None = None,
                 unbind_callback: Callable | None = None,
                 can_apply_callback: Callable | None = None,
                 confirm_callback: Callable | None = None,
                 notify_callback: Callable | None = None,
                 conflict_callback: Callable | None = None):
        self._targets_provider = targets_provider
        self._active_key_provider = active_key_provider
        self._apply_callback = apply_callback
        self._unbind_callback = unbind_callback
        self._can_apply_callback = can_apply_callback
        self._confirm_callback = confirm_callback
        self._notify_callback = notify_callback
        self._conflict_callback = conflict_callback

    def board_targets(self) -> list[BoardTarget]:
        if self._targets_provider is None:
            return []
        try:
            raw = self._targets_provider() or []
        except Exception:
            return []
        out = []
        for item in list(raw):
            target = _coerce_target(item)
            if target is not None:
                out.append(target)
        return out

    def active_board_key(self) -> str | None:
        if self._active_key_provider is None:
            return None
        try:
            value = self._active_key_provider()
        except Exception:
            return None
        return str(value) if value else None

    def apply_snapshot(self, board_key: str, snapshot: dict) -> tuple[bool, str]:
        if self._apply_callback is None:
            return False, _tr("ui.sensor_lib.no_board_apply")
        try:
            result = self._apply_callback(board_key, snapshot)
        except Exception as exc:
            return False, str(exc)
        if isinstance(result, tuple) and len(result) >= 2:
            return bool(result[0]), str(result[1])
        return bool(result), ""

    def unbind_board(self, board_key: str) -> tuple[bool, str]:
        if self._unbind_callback is None:
            return False, _tr("ui.sensor_lib.no_board_apply")
        try:
            result = self._unbind_callback(board_key)
        except Exception as exc:
            return False, str(exc)
        if isinstance(result, tuple) and len(result) >= 2:
            return bool(result[0]), str(result[1])
        return bool(result), ""

    def can_apply(self, board_key: str, device: Device, revision: Revision) -> tuple[bool, str]:
        if self._can_apply_callback is None:
            return True, ""
        try:
            result = self._can_apply_callback(board_key, device, revision)
        except Exception as exc:
            return False, str(exc)
        if isinstance(result, tuple) and len(result) >= 2:
            return bool(result[0]), str(result[1])
        return bool(result), ""

    def confirm(self, title: str, text: str) -> bool:
        "ZH: 默认询问框；测试或集成方可覆盖（回调或子类）。 EN: Default question dialog; tests/integration may override (callback or subclass)."
        if self._confirm_callback is not None:
            try:
                return bool(self._confirm_callback(title, text))
            except Exception:
                return False
        ans = QMessageBox.question(None, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return ans == QMessageBox.Yes

    def notify(self, level: str, text: str) -> None:
        if self._notify_callback is not None:
            try:
                self._notify_callback(level, text)
            except Exception:
                pass

    def conflict_choice(self, exc: DeviceConflictError, *, can_save_as: bool = False) -> str:
        "ZH: 多实例冲突选择：reload / save_as / cancel。 EN: Multi-instance conflict choice: reload / save_as / cancel."
        if self._conflict_callback is not None:
            try:
                return str(self._conflict_callback(exc, can_save_as))
            except Exception:
                return "cancel"
        box = QMessageBox()
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(_tr("ui.sensor_lib.conflict_title"))
        cur = getattr(exc, "current", None)
        box.setText(_tr("ui.sensor_lib.conflict_body", _0=(cur.name if cur is not None else "")))
        reload_btn = box.addButton(_tr("ui.sensor_lib.conflict_reload"), QMessageBox.AcceptRole)
        save_btn = box.addButton(_tr("ui.sensor_lib.conflict_save_as"), QMessageBox.ActionRole) if can_save_as else None
        box.addButton(_tr("ui.sensor_lib.conflict_cancel"), QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is reload_btn:
            return "reload"
        if save_btn is not None and clicked is save_btn:
            return "save_as"
        return "cancel"


# --------------------------------------------------------------------------- results | ZH: 结果
@dataclass
class ApplyResult:
    ok: bool = False
    applied: bool = False
    saved: bool = False
    message: str = ""
    snapshot: dict | None = None
    board_key: str = ""
    target_label: str = ""
    warnings: list = field(default_factory=list)


@dataclass
class SaveResult:
    ok: bool = False
    status: str = ""
    device: Device | None = None
    revision: Revision | None = None
    message: str = ""
    warnings: list = field(default_factory=list)
    apply: ApplyResult | None = None


# --------------------------------------------------------------------------- controller | ZH: 控制器
class LibraryController(QObject):
    changed = Signal()
    message = Signal(str, str)
    applied = Signal(str, dict)
    unbound = Signal(str)
    targetsChanged = Signal()

    def __init__(self, library: SensorLibrary, host: LibraryHost | None = None, parent=None):
        super().__init__(parent)
        self.library = library
        self.host = host or LibraryHost()
        self.last_message: tuple[str, str] = ("info", "")
        self.last_targets_error = ""

    # ---------------------------------------------------------------- reporting
    def _report(self, level: str, text: str) -> None:
        self.last_message = (level, text or "")
        self.message.emit(level, text or "")
        try:
            self.host.notify(level, text or "")
        except Exception:
            pass

    def confirm(self, title: str, text: str) -> bool:
        try:
            return bool(self.host.confirm(title, text))
        except Exception:
            return False

    def ask_conflict(self, exc: DeviceConflictError, *, can_save_as: bool = False) -> str:
        try:
            choice = self.host.conflict_choice(exc, can_save_as=can_save_as)
        except Exception:
            return "cancel"
        return choice if choice in ("reload", "save_as", "cancel") else "cancel"

    # ---------------------------------------------------------------- targets
    def targets(self) -> list[BoardTarget]:
        try:
            raw = self.host.board_targets() or []
        except Exception as exc:
            self.last_targets_error = str(exc)
            raw = []
        out: list[BoardTarget] = []
        seen = set()
        for item in list(raw):
            target = _coerce_target(item)
            if target is None or target.key in seen:
                continue
            seen.add(target.key)
            out.append(target)
        return out

    def target(self, key: str | None) -> BoardTarget | None:
        if not key:
            return None
        for target in self.targets():
            if target.key == key:
                return target
        return None

    def active_target(self) -> BoardTarget | None:
        key = None
        try:
            key = self.host.active_board_key()
        except Exception:
            key = None
        materialized = self.targets()
        if key:
            for target in materialized:
                if target.key == str(key):
                    return target
        return None

    def editable_targets(self) -> list[BoardTarget]:
        return [t for t in self.targets() if t.connected and not t.locked_reason]

    def targets_changed(self) -> None:
        self.targetsChanged.emit()

    # ---------------------------------------------------------------- binding helpers
    def last_used_for(self, target: BoardTarget) -> dict | None:
        try:
            ref = self.library.last_used(target.scope())
        except Exception:
            ref = None
        if ref is None:
            return None
        resolved = self.library.resolve_binding(ref)
        return {"ref": ref, "device": resolved[0] if resolved else None,
                "revision": resolved[1] if resolved else None}

    def binding_lookup(self, snapshot: Mapping | None) -> tuple[Device | None, Revision | None]:
        if not isinstance(snapshot, Mapping):
            return None, None
        did = snapshot.get("device_id"); rid = snapshot.get("revision_id")
        if not did:
            return None, None
        dev = self.library.get_device(did)
        if dev is None:
            return None, None
        rev = dev.revision(str(rid)) if rid else dev.default_revision()
        return dev, rev

    def compatibility_warnings(self, device: Device, target: BoardTarget) -> list[str]:
        warnings: list[str] = []
        dshape = device.array_shape()
        tshape = (target.rows, target.cols) if target.rows and target.cols else None
        if dshape and tshape and tuple(dshape) != tuple(tshape):
            warnings.append(_tr("ui.sensor_lib.size_mismatch_warning",
                                _0=array_text(*dshape), _1=array_text(*tshape)))
        elif not dshape:
            warnings.append(_tr("ui.sensor_lib.generic_curve_note"))
        if device.archived:
            warnings.append(_tr("ui.sensor_lib.archived_apply_warning"))
        return warnings

    def _apply_confirm_text(self, target: BoardTarget, device: Device, revision: Revision,
                            method: str, warnings: list[str]) -> str:
        lines = [
            _tr("ui.sensor_lib.apply_confirm_body", _0=device.name,
                _1=revision.display_version, _2=_method_label(method),
                _3=target.display_label()),
            _tr("ui.sensor_lib.apply_confirm_note"),
        ]
        for warning in warnings:
            lines.append("• " + warning)
        return "\n".join(lines)

    # ---------------------------------------------------------------- apply / unbind
    def apply(self, device_id, revision_id: str | None, board_key: str, *, method: str | None = None,
              target_token: str | None = None, confirm: bool = True, notify: bool = True) -> ApplyResult:
        "ZH: 显式应用：确认目标/尺寸 → 重新核实板卡（token/锁定）→ 复制完整快照 → 宿主应用 → 记录引用与上次使用。 EN: Explicit apply: confirm target/size -> revalidate board (token/lock) -> copy full snapshot -> host apply -> record reference and last used."
        res = ApplyResult(board_key=str(board_key or ""))

        def fail(message: str, level: str = "error") -> ApplyResult:
            res.ok = False; res.message = message
            if notify:
                self._report(level, message)
            return res

        target = self.target(board_key)
        if target is None or not target.connected:
            return fail(_tr("ui.sensor_lib.apply_target_missing"))
        if target_token is not None and target.token != target_token:
            return fail(_tr("ui.sensor_lib.apply_target_changed"))
        if target.locked_reason:
            return fail(_tr("ui.sensor_lib.locked", _0=target.locked_reason))
        dev = self.library.get_device(device_id)
        if dev is None:
            return fail(_tr("ui.sensor_lib.apply_failed", _0=_tr("sensor.lib.device_not_found", _0=str(device_id))))
        rev = dev.revision(str(revision_id)) if revision_id else dev.default_revision()
        if rev is None:
            return fail(_tr("ui.sensor_lib.revision_missing"))
        allowed, why = self.host.can_apply(target.key, dev, rev)
        if not allowed:
            return fail(why or _tr("ui.sensor_lib.apply_failed", _0=""))
        warnings = self.compatibility_warnings(dev, target)
        try:
            snapshot = self.library.snapshot_for(dev.device_id, rev.revision_id, method=method)
        except Exception as exc:
            return fail(_tr("ui.sensor_lib.apply_failed", _0=str(exc)))
        effective_method = str(snapshot.get("method") or method or rev.method)
        if confirm and not self.confirm(_tr("ui.sensor_lib.apply_confirm_title"),
                                        self._apply_confirm_text(target, dev, rev, effective_method, warnings)):
            res.message = _tr("ui.sensor_lib.apply_cancelled")
            if notify:
                self._report("info", res.message)
            return res
        # ZH: 确认期间可能切换板卡/重连/开始录制——再次核实目标与锁定状态。
        # EN: The board may switch/reconnect/start recording while confirming — revalidate target and lock.
        current = self.target(board_key)
        if current is None or not current.connected:
            return fail(_tr("ui.sensor_lib.apply_target_missing"))
        if target_token is not None and current.token != target_token:
            return fail(_tr("ui.sensor_lib.apply_target_changed"))
        if current.locked_reason:
            return fail(_tr("ui.sensor_lib.locked", _0=current.locked_reason))
        try:
            ok, msg = self.host.apply_snapshot(current.key, snapshot)
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            return fail(_tr("ui.sensor_lib.apply_failed", _0=msg or _tr("ui.sensor_lib.apply_unknown_error")))
        res.ok = True; res.applied = True; res.snapshot = snapshot
        res.target_label = current.display_label(); res.warnings = warnings
        try:
            self.library.record_binding(
                current.scope(), dev.device_id, rev.revision_id,
                board_model=current.model, board_uid=current.uid,
                board_label=current.display_label(), simulated=current.simulated)
        except Exception as exc:
            res.warnings.append(_tr("ui.sensor_lib.binding_record_failed", _0=str(exc)))
        res.message = _tr("ui.sensor_lib.apply_ok", _0=res.target_label, _1=dev.name,
                          _2=rev.display_version)
        if notify:
            self._report("ok", res.message)
        self.applied.emit(current.key, snapshot)
        self.changed.emit()
        return res

    def apply_ephemeral(self, curve: calib.Curve, board_key: str, *, method: str = "pchip",
                        target_token: str | None = None, confirm: bool = True,
                        display_name: str = "", notify: bool = True) -> ApplyResult:
        "ZH: 一次性应用（不入库）：不写器件文件，成功后清除该板旧的库引用记录。 EN: One-off apply (not stored): writes no device file and clears the board's old library reference on success."
        res = ApplyResult(board_key=str(board_key or ""), saved=False)

        def fail(message: str, level: str = "error") -> ApplyResult:
            res.ok = False; res.message = message
            if notify:
                self._report(level, message)
            return res

        target = self.target(board_key)
        if target is None or not target.connected:
            return fail(_tr("ui.sensor_lib.apply_target_missing"))
        if target_token is not None and target.token != target_token:
            return fail(_tr("ui.sensor_lib.apply_target_changed"))
        if target.locked_reason:
            return fail(_tr("ui.sensor_lib.locked", _0=target.locked_reason))
        name = display_name or sl.suggest_device_name(curve) or _tr("sensor.lib.untitled")
        if confirm and not self.confirm(_tr("ui.sensor_lib.import_ephemeral_confirm_title"),
                                        _tr("ui.sensor_lib.import_ephemeral_confirm_body",
                                            _0=name, _1=target.display_label())):
            res.message = _tr("ui.sensor_lib.apply_cancelled")
            if notify:
                self._report("info", res.message)
            return res
        current = self.target(board_key)
        if current is None or not current.connected:
            return fail(_tr("ui.sensor_lib.apply_target_missing"))
        if target_token is not None and current.token != target_token:
            return fail(_tr("ui.sensor_lib.apply_target_changed"))
        if current.locked_reason:
            return fail(_tr("ui.sensor_lib.locked", _0=current.locked_reason))
        snapshot = sl.snapshot_from_curve(curve, method=method)
        try:
            ok, msg = self.host.apply_snapshot(current.key, snapshot)
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            return fail(_tr("ui.sensor_lib.import_ephemeral_failed", _0=msg or _tr("ui.sensor_lib.apply_unknown_error")))
        try:
            self.library.clear_binding(current.scope())
        except Exception as exc:
            res.warnings.append(_tr("ui.sensor_lib.binding_record_failed", _0=str(exc)))
        res.ok = True; res.applied = True; res.snapshot = snapshot; res.target_label = current.display_label()
        res.message = _tr("ui.sensor_lib.import_ephemeral_ok", _0=res.target_label)
        if notify:
            self._report("ok", res.message)
        self.applied.emit(current.key, snapshot)
        self.changed.emit()
        return res

    def unbind(self, board_key: str, *, confirm: bool = True, notify: bool = True) -> dict:
        target = self.target(board_key)
        if target is None:
            message = _tr("ui.sensor_lib.apply_target_missing")
            if notify:
                self._report("error", message)
            return {"ok": False, "message": message}
        if target.locked_reason:
            message = _tr("ui.sensor_lib.locked", _0=target.locked_reason)
            if notify:
                self._report("error", message)
            return {"ok": False, "message": message}
        if target.binding is None:
            message = _tr("ui.sensor_lib.binding_none")
            if notify:
                self._report("info", message)
            return {"ok": True, "message": message}
        if confirm and not self.confirm(_tr("ui.sensor_lib.confirm_unbind_title"),
                                        _tr("ui.sensor_lib.confirm_unbind_body", _0=target.display_label())):
            message = _tr("ui.sensor_lib.unbound_cancelled")
            if notify:
                self._report("info", message)
            return {"ok": False, "message": message}
        current = self.target(board_key)
        if current is None or not current.connected:
            message = _tr("ui.sensor_lib.apply_target_missing")
            if notify:
                self._report("error", message)
            return {"ok": False, "message": message}
        if current.locked_reason:
            message = _tr("ui.sensor_lib.locked", _0=current.locked_reason)
            if notify:
                self._report("error", message)
            return {"ok": False, "message": message}
        try:
            ok, msg = self.host.unbind_board(current.key)
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            message = _tr("ui.sensor_lib.unbind_failed", _0=msg or _tr("ui.sensor_lib.apply_unknown_error"))
            if notify:
                self._report("error", message)
            return {"ok": False, "message": message}
        try:
            self.library.clear_binding(current.scope())
        except Exception as exc:
            msg = str(exc)
        message = _tr("ui.sensor_lib.unbound_ok", _0=current.display_label())
        if notify:
            self._report("ok", message)
        self.unbound.emit(current.key)
        self.changed.emit()
        return {"ok": True, "message": message}

    # ---------------------------------------------------------------- conflict-aware simple ops
    def _copy_name(self, base: str) -> str:
        base = (base or "").strip() or _tr("sensor.lib.untitled")
        cand = _tr("ui.sensor_lib.copy_name", _0=base)
        if not self.library.find_same_name(cand):
            return cand
        for n in range(2, 100):
            cand = _tr("ui.sensor_lib.copy_name_n", _0=base, _1=n)
            if not self.library.find_same_name(cand):
                return cand
        return cand

    def add_revision(self, device_id, revision: Revision, *, display_version: str | None = None,
                     set_default: bool = False, etag: str | None = None,
                     notify: bool = True) -> dict:
        "ZH: 追加修订（含冲突处置）：冲突时可重新加载并重试，或把待保存修订另存为新器件。 EN: Append a revision with conflict handling: reload and retry, or save the pending revision as a new device."
        try:
            updated = self.library.add_revision(device_id, revision, set_default=set_default,
                                                display_version=display_version, etag=etag)
            new_rev = updated.revisions[-1]
            message = _tr("ui.sensor_lib.new_revision_ok", _0=new_rev.display_version, _1=_method_label(new_rev.method))
            self._report("ok", message)
            self.changed.emit()
            return {"ok": True, "status": "added", "device": updated, "revision": new_rev, "message": message}
        except DeviceConflictError as exc:
            choice = self.ask_conflict(exc, can_save_as=True)
            if choice == "reload":
                self.library.reload()
                try:
                    updated = self.library.add_revision(device_id, revision, set_default=set_default,
                                                        display_version=display_version, etag=None)
                except Exception as exc2:
                    message = _tr("ui.sensor_lib.new_revision_failed", _0=str(exc2))
                    self._report("error", message)
                    self.changed.emit()
                    return {"ok": False, "status": "error", "message": message, "conflict": exc}
                new_rev = updated.revisions[-1]
                message = _tr("ui.sensor_lib.new_revision_ok", _0=new_rev.display_version, _1=_method_label(new_rev.method))
                self._report("ok", message)
                self.changed.emit()
                return {"ok": True, "status": "added_after_reload", "device": updated, "revision": new_rev, "message": message}
            if choice == "save_as":
                base = exc.current or self.library.get_device(device_id)
                pending = copy.deepcopy(revision)
                try:
                    new_dev = self.library.create_device(
                        self._copy_name(base.name if base is not None else ""), [pending],
                        model=(base.model if base is not None else ""),
                        vendor=(base.vendor if base is not None else ""),
                        batch=(base.batch if base is not None else ""),
                        serial=(base.serial if base is not None else ""),
                        tags=(base.tags if base is not None else []),
                        notes=(base.notes if base is not None else ""))
                except Exception as exc2:
                    message = _tr("ui.sensor_lib.new_revision_failed", _0=str(exc2))
                    self._report("error", message)
                    return {"ok": False, "status": "error", "message": message, "conflict": exc}
                # ZH: 另存后刷新缓存，让界面同时看到其他窗口的修改与新副本。 EN: Reload after save-as so the UI sees both the other window's change and the new copy.
                try:
                    self.library.reload()
                except Exception:
                    pass
                message = _tr("ui.sensor_lib.new_revision_saved_as", _0=new_dev.name)
                self._report("warn", message)
                self.changed.emit()
                return {"ok": True, "status": "saved_as", "device": new_dev,
                        "revision": new_dev.revisions[-1], "message": message}
            message = _tr("ui.sensor_lib.conflict_cancelled")
            self._report("info", message)
            return {"ok": False, "status": "cancelled", "message": message, "conflict": exc}
        except Exception as exc:
            message = _tr("ui.sensor_lib.new_revision_failed", _0=str(exc))
            self._report("error", message)
            return {"ok": False, "status": "error", "message": message}

    def rename(self, device_id, new_name: str, *, etag: str | None = None, notify: bool = True) -> dict:
        try:
            dev = self.library.rename_device(device_id, new_name, etag=etag)
            message = _tr("ui.sensor_lib.rename_ok", _0=dev.name)
            if notify:
                self._report("ok", message)
            self.changed.emit()
            return {"ok": True, "device": dev, "message": message}
        except DeviceConflictError as exc:
            choice = self.ask_conflict(exc, can_save_as=False)
            if choice == "reload":
                self.library.reload()
                message = _tr("ui.sensor_lib.conflict_reloaded")
                if notify:
                    self._report("warn", message)
                self.changed.emit()
                return {"ok": False, "status": "reloaded", "message": message, "conflict": exc}
            message = _tr("ui.sensor_lib.conflict_cancelled")
            if notify:
                self._report("info", message)
            return {"ok": False, "status": "cancelled", "message": message, "conflict": exc}
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "error", "message": message}

    def set_default(self, device_id, revision_id: str, *, etag: str | None = None, notify: bool = True) -> dict:
        try:
            dev = self.library.set_default_revision(device_id, revision_id, etag=etag)
            rev = dev.revision(revision_id) or dev.default_revision()
            message = _tr("ui.sensor_lib.default_set", _0=(rev.display_version if rev else ""))
            if notify:
                self._report("ok", message)
            self.changed.emit()
            return {"ok": True, "device": dev, "message": message}
        except DeviceConflictError as exc:
            choice = self.ask_conflict(exc, can_save_as=False)
            if choice == "reload":
                self.library.reload()
                try:
                    dev = self.library.set_default_revision(device_id, revision_id, etag=None)
                except Exception as exc2:
                    message = _tr("ui.sensor_lib.operation_failed", _0=str(exc2))
                    if notify:
                        self._report("error", message)
                    self.changed.emit()
                    return {"ok": False, "status": "error", "message": message}
                rev = dev.revision(revision_id) or dev.default_revision()
                message = _tr("ui.sensor_lib.default_set", _0=(rev.display_version if rev else ""))
                if notify:
                    self._report("ok", message)
                self.changed.emit()
                return {"ok": True, "status": "reloaded", "device": dev, "message": message}
            message = _tr("ui.sensor_lib.conflict_cancelled")
            if notify:
                self._report("info", message)
            return {"ok": False, "status": "cancelled", "message": message}
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "error", "message": message}

    def archive(self, device_id, *, unarchive: bool = False, confirm: bool = True,
                etag: str | None = None, notify: bool = True) -> dict:
        dev = self.library.get_device(device_id)
        if dev is None:
            message = _tr("ui.sensor_lib.operation_failed", _0=_tr("sensor.lib.device_not_found", _0=str(device_id)))
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "missing", "message": message}
        if not unarchive and confirm:
            if not self.confirm(_tr("ui.sensor_lib.archive_confirm_title"),
                                _tr("ui.sensor_lib.archive_confirm_body", _0=dev.name)):
                message = _tr("ui.sensor_lib.cancelled")
                if notify:
                    self._report("info", message)
                return {"ok": False, "status": "cancelled", "message": message}
        try:
            updated = (self.library.unarchive_device(device_id, etag=etag) if unarchive
                       else self.library.archive_device(device_id, etag=etag))
            message = (_tr("ui.sensor_lib.unarchive_ok", _0=updated.name) if unarchive
                       else _tr("ui.sensor_lib.archive_ok", _0=updated.name))
            if notify:
                self._report("ok", message)
            self.changed.emit()
            return {"ok": True, "device": updated, "message": message}
        except DeviceConflictError as exc:
            choice = self.ask_conflict(exc, can_save_as=False)
            if choice == "reload":
                self.library.reload()
                message = _tr("ui.sensor_lib.conflict_reloaded")
                if notify:
                    self._report("warn", message)
                self.changed.emit()
                return {"ok": False, "status": "reloaded", "message": message, "conflict": exc}
            message = _tr("ui.sensor_lib.conflict_cancelled")
            if notify:
                self._report("info", message)
            return {"ok": False, "status": "cancelled", "message": message}
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "error", "message": message}

    def duplicate(self, device_id, new_name: str | None = None, *, etag: str | None = None,
                  notify: bool = True) -> dict:
        try:
            dev = self.library.duplicate_device(device_id, new_name, etag=etag)
            message = _tr("ui.sensor_lib.duplicate_ok", _0=dev.name)
            if notify:
                self._report("ok", message)
            self.changed.emit()
            return {"ok": True, "device": dev, "message": message}
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "error", "message": message}

    def delete_impact(self, device_id) -> dict:
        "ZH: 合并库引用记录与宿主当前绑定，给出删除影响（引用板卡、修订数）。 EN: Merge library references and host live bindings for delete impact (referencing boards, revision count)."
        impact = self.library.delete_impact(device_id)
        refs = list(impact.get("references") or [])
        known = {(str(r.get("scope") or ""), str(r.get("revision_id") or "")) for r in refs}
        for target in self.targets():
            binding = target.binding
            if not isinstance(binding, Mapping):
                continue
            if str(binding.get("device_id") or "") != str(device_id):
                continue
            rid = str(binding.get("revision_id") or "")
            scope = target.scope()
            if (scope, rid) in known:
                continue
            refs.append({"scope": scope, "device_id": str(device_id), "revision_id": rid,
                         "board_model": target.model, "board_uid": target.uid,
                         "board_label": target.display_label(), "simulated": target.simulated,
                         "persistent": not scope.startswith("session:"), "updated_utc": "", "live": True})
            known.add((scope, rid))
        impact["references"] = refs
        impact["can_delete"] = not refs
        return impact

    def delete_device(self, device_id, *, confirm: bool = True, notify: bool = True) -> dict:
        try:
            impact = self.delete_impact(device_id)
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "error", "message": message}
        refs = impact.get("references") or []
        if refs:
            labels = ", ".join(str(r.get("board_label") or r.get("scope") or "") for r in refs[:4])
            message = _tr("ui.sensor_lib.delete_referenced", _0=impact.get("name", ""),
                          _1=str(len(refs)), _2=labels)
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "referenced", "message": message, "impact": impact}
        if confirm and not self.confirm(_tr("ui.sensor_lib.delete_confirm_title"),
                                        _tr("ui.sensor_lib.delete_confirm_body", _0=impact.get("name", ""),
                                            _1=str(impact.get("revision_count", 0)))):
            message = _tr("ui.sensor_lib.delete_cancelled")
            if notify:
                self._report("info", message)
            return {"ok": False, "status": "cancelled", "message": message, "impact": impact}
        try:
            self.library.delete_device(device_id, confirm=True, force=False)
            message = _tr("ui.sensor_lib.delete_ok", _0=impact.get("name", ""))
            if notify:
                self._report("ok", message)
            self.changed.emit()
            return {"ok": True, "status": "deleted", "message": message, "impact": impact}
        except DeviceConflictError as exc:
            choice = self.ask_conflict(exc, can_save_as=False)
            if choice == "reload":
                self.library.reload()
                message = _tr("ui.sensor_lib.conflict_reloaded")
                if notify:
                    self._report("warn", message)
                self.changed.emit()
                return {"ok": False, "status": "reloaded", "message": message, "conflict": exc}
            message = _tr("ui.sensor_lib.conflict_cancelled")
            if notify:
                self._report("info", message)
            return {"ok": False, "status": "cancelled", "message": message, "conflict": exc}
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return {"ok": False, "status": "error", "message": message}

    # ---------------------------------------------------------------- save curves/devices
    def check_curve(self, curve: calib.Curve, name: str) -> CurveImportCheck:
        return self.library.check_curve_import(curve, name)

    def save_curve(self, curve: calib.Curve, name: str, *, method: str = "pchip",
                   model: str = "", vendor: str = "", batch: str = "", serial: str = "",
                   tags=None, notes: str = "", rows=None, cols=None,
                   input_unit_r: str | None = None, input_unit_p: str | None = None,
                   conflict_choice: str = "auto", target_device_id: str | None = None,
                   notify: bool = True) -> SaveResult:
        """ZH: 保存解析后的曲线为器件/新修订。conflict_choice: auto（同内容复用，其余新建）、reuse、new、new_version、cancel。
        EN: Save a parsed curve as a device/revision. conflict_choice: auto (reuse identical, else new), reuse, new, new_version, cancel.
        """
        clean_name = str(name or "").strip()
        if not clean_name:
            message = _tr("ui.sensor_lib.import_name_required")
            if notify:
                self._report("error", message)
            return SaveResult(ok=False, status="error", message=message)
        check = self.check_curve(curve, clean_name)
        choice = conflict_choice or "auto"
        if choice == "auto":
            if check.status == "identical":
                choice = "reuse"
            elif check.status == "new":
                choice = "new"
            else:
                # ZH: 同名不同数据绝不自动新建/覆盖；调用方必须明确选择新建或另存新修订。
                # EN: Same name with different data never auto-creates/overwrites; the caller must choose new device or new revision explicitly.
                message = _tr("ui.sensor_lib.import_name_conflict", _0=clean_name)
                if notify:
                    self._report("warn", message)
                return SaveResult(ok=False, status="name_conflict", message=message)
        if choice == "cancel":
            return SaveResult(ok=False, status="cancelled", message=_tr("ui.sensor_lib.cancelled"))
        in_r = input_unit_r if input_unit_r is not None else str(getattr(curve, "unit_r", "") or "Ω")
        in_p = input_unit_p if input_unit_p is not None else str(getattr(curve, "unit_p", "") or "kPa")
        metadata = dict(model=model, vendor=vendor, batch=batch, serial=serial,
                        tags=list(tags or []), notes=notes)
        if choice == "reuse":
            match = None
            if check.same_name_identical:
                match = check.same_name_identical[0]
            elif check.identical:
                match = check.identical[0]
            if match is None:
                message = _tr("ui.sensor_lib.operation_failed", _0=_tr("sensor.lib.nothing_to_reuse"))
                if notify:
                    self._report("error", message)
                return SaveResult(ok=False, status="error", message=message)
            dev = self.library.get_device(match["device_id"])
            rev = dev.revision(match["revision_id"]) if dev is not None else None
            if dev is None or rev is None:
                message = _tr("ui.sensor_lib.operation_failed", _0=_tr("sensor.lib.nothing_to_reuse"))
                if notify:
                    self._report("error", message)
                return SaveResult(ok=False, status="error", message=message)
            message = _tr("ui.sensor_lib.import_same_content", _0=dev.name, _1=rev.display_version)
            if notify:
                self._report("info", message)
            return SaveResult(ok=True, status="existing", device=dev, revision=rev,
                              message=message, warnings=[])
        if choice == "new_version":
            target = target_device_id
            if not target:
                if check.same_name_identical:
                    target = check.same_name_identical[0]["device_id"]
                elif check.identical:
                    target = check.identical[0]["device_id"]
                elif check.same_name_devices:
                    target = check.same_name_devices[0].device_id
            if not target:
                message = _tr("ui.sensor_lib.operation_failed", _0=_tr("sensor.lib.no_target_for_merge", _0=clean_name))
                if notify:
                    self._report("error", message)
                return SaveResult(ok=False, status="error", message=message)
            rev = sl.revision_from_curve(curve, method=method, notes=notes, input_unit_r=in_r,
                                         input_unit_p=in_p, display_version="")
            result = self.add_revision(target, rev, etag=None, notify=False)
            if result.get("ok"):
                message = str(result.get("message", ""))
                if notify:
                    self._report("ok", message)
                return SaveResult(ok=True, status="new_revision", device=result["device"],
                                  revision=result["revision"], message=message)
            message = str(result.get("message") or "")
            if notify and message:
                self._report("error", message)
            return SaveResult(ok=False, status=str(result.get("status") or "error"), message=message)
        if choice != "new":
            message = _tr("ui.sensor_lib.operation_failed", _0=str(choice))
            if notify:
                self._report("error", message)
            return SaveResult(ok=False, status="error", message=message)
        rev = sl.revision_from_curve(curve, method=method, notes=notes, input_unit_r=in_r,
                                     input_unit_p=in_p, display_version="v1")
        try:
            dev = self.library.create_device(clean_name, [rev], model=model, vendor=vendor,
                                             batch=batch, serial=serial, tags=tags,
                                             notes=notes, array_rows=rows, array_cols=cols)
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return SaveResult(ok=False, status="error", message=message)
        message = _tr("ui.sensor_lib.saved_only", _0=dev.name, _1=dev.default_revision().display_version)
        if notify:
            self._report("ok", message)
        self.changed.emit()
        return SaveResult(ok=True, status="created", device=dev, revision=dev.default_revision(),
                          message=message)

    def save_snapshot(self, snapshot: Mapping, name: str, *, method: str | None = None,
                      model: str = "", serial: str = "", tags=None, notes: str = "",
                      conflict_choice: str = "auto", target_device_id: str | None = None,
                      notify: bool = True) -> SaveResult:
        "ZH: 从已绑定快照另存（点已是 Ω/kPa，不再换算）。 EN: Save from a bound snapshot (points already Ω/kPa, never rescaled)."
        try:
            curve = _curve_from_snapshot(snapshot)
        except Exception as exc:
            message = _tr("ui.sensor_lib.operation_failed", _0=str(exc))
            if notify:
                self._report("error", message)
            return SaveResult(ok=False, status="error", message=message)
        eff_method = method or str(snapshot.get("method") or "pchip")
        in_r = str(snapshot.get("input_unit_r") or snapshot.get("unit_r") or "Ω")
        in_p = str(snapshot.get("input_unit_p") or snapshot.get("unit_p") or "kPa")
        return self.save_curve(curve, name, method=eff_method, model=model, serial=serial,
                               tags=tags, notes=notes, input_unit_r=in_r, input_unit_p=in_p,
                               conflict_choice=conflict_choice, target_device_id=target_device_id,
                               notify=notify)

    def import_device(self, path, *, mode: str = "new", target_device_id: str | None = None,
                      new_name: str | None = None, allow_same_name: bool = False,
                      set_default: bool = False, notify: bool = True) -> ImportOutcome:
        try:
            outcome = self.library.import_device_file(
                path, mode=mode, target_device_id=target_device_id, new_name=new_name,
                allow_same_name=allow_same_name, set_default=set_default)
        except Exception as exc:
            self._report("error", _tr("ui.sensor_lib.json_import_failed", _0=str(exc)))
            raise
        if outcome.status == "reused":
            message = _tr("ui.sensor_lib.json_import_ok_reused", _0=outcome.device.name if outcome.device else "")
        elif outcome.status == "merged":
            message = _tr("ui.sensor_lib.json_import_ok_merged",
                          _0=outcome.device.name if outcome.device else "", _1=str(len(outcome.added_revisions)))
        else:
            message = _tr("ui.sensor_lib.json_import_ok_new", _0=outcome.device.name if outcome.device else "")
        if notify:
            self._report("ok", message)
        self.changed.emit()
        return outcome

    def reload_library(self) -> dict:
        try:
            devices = self.library.reload()
        except Exception as exc:
            self._report("error", _tr("ui.sensor_lib.operation_failed", _0=str(exc)))
            return {"ok": False, "count": 0, "problems": 0}
        problems = len(self.library.problems)
        message = _tr("ui.sensor_lib.loaded", _0=str(len(devices)))
        if problems:
            message += " " + _tr("ui.sensor_lib.problems", _0=str(problems))
        self._report("warn" if problems else "ok", message)
        self.changed.emit()
        return {"ok": True, "count": len(devices), "problems": problems, "message": message}


# --------------------------------------------------------------------------- chart | ZH: 图表
class CurveChart(QWidget):
    "ZH: 原始数据点与实际插值线（R 横轴可切换对数显示；压力换算复用 calibration.pressure_for_resistance）。 EN: Raw points and actual interpolation line (R x-axis can switch to log; pressure conversion reuses calibration.pressure_for_resistance)."

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setObjectName("sensorCurveChart")
        self._points: list[tuple[float, float]] = []
        self._method = "pchip"
        self.log_x = False
        self._device = None
        self._revision = None
        self._empty_text = _tr("ui.sensor_lib.chart_empty")

    def set_data(self, points=None, *, method: str = "pchip", device=None, revision=None,
                 log_x: bool | None = None) -> None:
        self._points = [(float(r), float(p)) for r, p in (points or [])]
        self._method = "linear" if str(method) == "linear" else "pchip"
        self._device = device
        self._revision = revision
        if log_x is not None:
            self.log_x = bool(log_x)
        self.update()

    def set_log_x(self, enabled: bool) -> None:
        self.log_x = bool(enabled)
        self.update()

    def curve(self) -> calib.Curve | None:
        if len(self._points) < 2:
            return None
        return calib.Curve("chart", "chart", "", "Ω", "kPa", "未标注", list(self._points))

    def _map_x(self, r: float, rmin: float, rmax: float, x0: float, width: float) -> float:
        if rmax <= rmin:
            return x0 + width * 0.5
        if self.log_x:
            lo, hi = math.log10(max(rmin, 1e-12)), math.log10(max(rmax, 1e-12))
            if hi <= lo:
                return x0 + width * 0.5
            return x0 + width * ((math.log10(max(r, 1e-12)) - lo) / (hi - lo))
        return x0 + width * ((r - rmin) / (rmax - rmin))

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            pal = self.palette()
            bg = pal.color(QPalette.Base)
            fg = pal.color(QPalette.Text)
            dim = pal.color(QPalette.PlaceholderText) if hasattr(QPalette, "PlaceholderText") else pal.color(QPalette.Mid)
            accent = pal.color(QPalette.Highlight)
            rect = self.rect()
            p.fillRect(rect, bg)
            p.setPen(QPen(dim, 1))
            p.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
            self._empty_text = _tr("ui.sensor_lib.chart_empty")
            if len(self._points) < 2:
                p.setPen(fg)
                p.drawText(rect, int(Qt.AlignCenter), self._empty_text)
                return
            rmin = min(r for r, _ in self._points)
            rmax = max(r for r, _ in self._points)
            pmin = min(v for _, v in self._points)
            pmax = max(v for _, v in self._points)
            if pmax <= pmin:
                pmax = pmin + 1.0
            left, top, right, bottom = 64.0, 26.0, 18.0, 42.0
            x0 = left
            y0 = top
            width = max(10.0, rect.width() - left - right)
            height = max(10.0, rect.height() - top - bottom)
            font = QFont(self.font())
            font.setPointSizeF(max(7.0, min(10.0, font.pointSizeF() - 0.5 if font.pointSizeF() > 8 else 8.0)))
            p.setFont(font)
            # grid + ticks
            grid_pen = QPen(dim, 1, Qt.DotLine)
            p.setPen(grid_pen)
            for i in range(5):
                frac = i / 4.0
                gx = x0 + width * frac
                gy = y0 + height * (1.0 - frac)
                p.setPen(grid_pen)
                p.drawLine(QPointF(gx, y0), QPointF(gx, y0 + height))
                p.drawLine(QPointF(x0, gy), QPointF(x0 + width, gy))
            p.setPen(fg)
            # x tick labels
            if self.log_x:
                lo, hi = math.log10(max(rmin, 1e-12)), math.log10(max(rmax, 1e-12))
                for i in range(5):
                    frac = i / 4.0
                    val = 10 ** (lo + (hi - lo) * frac) if hi > lo else rmin
                    gx = x0 + width * frac
                    label = f"{val:.4g}"
                    p.drawText(QRectF(gx - 34, y0 + height + 4, 68, 16), int(Qt.AlignHCenter | Qt.AlignTop), label)
            else:
                for i in range(5):
                    frac = i / 4.0
                    val = rmin + (rmax - rmin) * frac
                    gx = x0 + width * frac
                    label = f"{val:.4g}"
                    p.drawText(QRectF(gx - 34, y0 + height + 4, 68, 16), int(Qt.AlignHCenter | Qt.AlignTop), label)
            for i in range(5):
                frac = i / 4.0
                val = pmin + (pmax - pmin) * frac
                gy = y0 + height * (1.0 - frac)
                label = f"{val:.4g}"
                p.drawText(QRectF(2, gy - 8, left - 8, 16), int(Qt.AlignRight | Qt.AlignVCenter), label)
            # axis titles
            r_title = _tr("ui.sensor_lib.chart_r_axis_log") if self.log_x else _tr("ui.sensor_lib.chart_r_axis")
            p.drawText(QRectF(x0, y0 + height + 22, width, 16), int(Qt.AlignHCenter | Qt.AlignTop), r_title)
            p.save()
            p.translate(13, y0 + height / 2.0)
            p.rotate(-90)
            p.drawText(QRectF(-height / 2.0 - 30, -8, height + 60, 16), int(Qt.AlignCenter), _tr("ui.sensor_lib.chart_p_axis"))
            p.restore()
            if self.log_x:
                p.setPen(dim)
                p.drawText(QRectF(rect.width() - 150, 6, 138, 16),
                           int(Qt.AlignRight | Qt.AlignVCenter), _tr("ui.sensor_lib.chart_log_badge"))
            # actual interpolation line using the same algorithm as live conversion
            curve = self.curve()
            samples = 240
            path = QPainterPath()
            started = False
            if self.log_x:
                lo = math.log10(max(rmin, 1e-12)); hi = math.log10(max(rmax, 1e-12))
                xs = [10 ** (lo + (hi - lo) * i / (samples - 1)) for i in range(samples)] if hi > lo else [rmin, rmax]
            else:
                xs = [rmin + (rmax - rmin) * i / (samples - 1) for i in range(samples)]
            for r in xs:
                v, _reason = calib.pressure_for_resistance(curve, float(r), self._method)
                if v is None:
                    continue
                px = self._map_x(float(r), rmin, rmax, x0, width)
                py = y0 + height * (1.0 - (float(v) - pmin) / (pmax - pmin))
                if not started:
                    path.moveTo(px, py); started = True
                else:
                    path.lineTo(px, py)
            if started:
                p.setPen(QPen(accent, 2.0))
                p.drawPath(path)
            # raw data points
            p.setPen(QPen(fg, 1.2))
            for r, v in self._points:
                px = self._map_x(float(r), rmin, rmax, x0, width)
                py = y0 + height * (1.0 - (float(v) - pmin) / (pmax - pmin))
                p.setBrush(accent)
                p.drawEllipse(QPointF(px, py), 3.3, 3.3)
            p.setBrush(Qt.NoBrush)
        except Exception:
            pass
        finally:
            p.end()


# --------------------------------------------------------------------------- dialogs | ZH: 对话框
def _name_conflict_choice(parent, name: str) -> str:
    "ZH: 同名不同数据的交互选择：new / new_version / cancel。 EN: Interactive same-name-different-data choice: new / new_version / cancel."
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(_tr("ui.sensor_lib.import_title"))
    box.setText(_tr("ui.sensor_lib.import_name_conflict", _0=name))
    new_btn = box.addButton(_tr("ui.sensor_lib.import_name_conflict_new"), QMessageBox.AcceptRole)
    ver_btn = box.addButton(_tr("ui.sensor_lib.import_name_conflict_version"), QMessageBox.ActionRole)
    box.addButton(_tr("ui.sensor_lib.import_cancel"), QMessageBox.RejectRole)
    box.exec()
    clicked = box.clickedButton()
    if clicked is new_btn:
        return "new"
    if clicked is ver_btn:
        return "new_version"
    return "cancel"


class ImportCurveDialog(QDialog):
    "ZH: CSV/XLSX 曲线导入预览与命名保存；单位歧义可明确确认后重新识别；保存/保存并应用/一次性应用。 EN: CSV/XLSX curve import preview and named save; unit ambiguity can be confirmed and re-detected; save / save-and-apply / one-off apply."

    def __init__(self, controller: LibraryController, path, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.path = str(path)
        self.imp = None
        self.curve = None
        self.save_result: SaveResult | None = None
        self.apply_result: ApplyResult | None = None
        self._unit_r_override = ""
        self._unit_p_override = ""
        self._name_auto = True
        self._target_tokens: dict[str, str] = {}
        self._target_labels: dict[str, str] = {}
        self.setWindowTitle(_tr("ui.sensor_lib.import_title"))
        self.resize(880, 650)
        self._build()
        self._parse()
        self._refresh_targets()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        title = QLabel(_tr("ui.sensor_lib.import_title"))
        title.setObjectName("heading")
        root.addWidget(title)
        self.file_label = QLabel(_tr("ui.sensor_lib.import_file") + "：" + Path(self.path).name)
        self.file_label.setObjectName("small")
        self.file_label.setWordWrap(True)
        root.addWidget(self.file_label)
        self.error_label = QLabel("")
        self.error_label.setObjectName("badgeErr")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.error_label)
        # unit confirmation row
        self.unit_frame = QWidget()
        uf = QHBoxLayout(self.unit_frame)
        uf.setContentsMargins(0, 0, 0, 0)
        self.unit_hint = QLabel("")
        self.unit_hint.setObjectName("badgeWarn")
        self.unit_hint.setWordWrap(True)
        uf.addWidget(self.unit_hint, 1)
        uf.addWidget(QLabel(_tr("ui.sensor_lib.import_unit_override_r")))
        self.unit_r_combo = QComboBox()
        for label, data in ((_tr("ui.sensor_lib.import_unit_auto"), ""), ("Ω", "Ω"), ("kΩ", "kΩ"),
                            ("MΩ", "MΩ"), ("mΩ", "mΩ")):
            self.unit_r_combo.addItem(label, data)
        uf.addWidget(self.unit_r_combo)
        uf.addWidget(QLabel(_tr("ui.sensor_lib.import_unit_override_p")))
        self.unit_p_combo = QComboBox()
        for label, data in ((_tr("ui.sensor_lib.import_unit_auto"), ""), ("Pa", "Pa"), ("kPa", "kPa"),
                            ("MPa", "MPa"), ("hPa", "hPa"), ("mPa", "mPa"), ("bar", "bar")):
            self.unit_p_combo.addItem(label, data)
        uf.addWidget(self.unit_p_combo)
        self.reparse_btn = QPushButton(_tr("ui.sensor_lib.import_reparse"))
        self.reparse_btn.clicked.connect(self._reparse)
        uf.addWidget(self.reparse_btn)
        self.unit_frame.setVisible(False)
        root.addWidget(self.unit_frame)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("summary")
        self.summary_label.setWordWrap(True)
        root.addWidget(self.summary_label)
        self.warn_label = QLabel("")
        self.warn_label.setObjectName("small")
        self.warn_label.setWordWrap(True)
        root.addWidget(self.warn_label)
        # body: chart+table left, form right
        body = QHBoxLayout()
        left = QVBoxLayout()
        self.chart = CurveChart()
        self.chart.setMinimumHeight(190)
        left.addWidget(self.chart, 1)
        self.points_table = QTableWidget()
        _populate_points_table(self.points_table, [], limit=MAX_PREVIEW_ROWS)
        left.addWidget(self.points_table)
        self.rows_note = QLabel("")
        self.rows_note.setObjectName("tiny")
        left.addWidget(self.rows_note)
        body.addLayout(left, 3)
        form = QVBoxLayout()
        def add_field(caption, widget):
            lab = QLabel(caption)
            lab.setObjectName("small")
            form.addWidget(lab)
            form.addWidget(widget)
        self.name_edit = QLineEdit()
        self.name_edit.textEdited.connect(self._name_edited)
        add_field(_tr("ui.sensor_lib.import_name"), self.name_edit)
        self.model_edit = QLineEdit()
        add_field(_tr("ui.sensor_lib.import_model"), self.model_edit)
        self.serial_edit = QLineEdit()
        add_field(_tr("ui.sensor_lib.import_serial"), self.serial_edit)
        self.array_edit = QLineEdit()
        self.array_edit.setPlaceholderText(_tr("ui.sensor_lib.field_array_placeholder"))
        add_field(_tr("ui.sensor_lib.field_array"), self.array_edit)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText(_tr("ui.sensor_lib.tags_placeholder"))
        add_field(_tr("ui.sensor_lib.import_tags"), self.tags_edit)
        self.notes_edit = QLineEdit()
        add_field(_tr("ui.sensor_lib.import_notes"), self.notes_edit)
        add_field(_tr("ui.sensor_lib.import_method"), self._make_method_combo())
        self.target_combo = QComboBox()
        self.target_combo.currentIndexChanged.connect(self._target_changed)
        add_field(_tr("ui.sensor_lib.import_target"), self.target_combo)
        self.target_hint = QLabel("")
        self.target_hint.setObjectName("tiny")
        self.target_hint.setWordWrap(True)
        form.addWidget(self.target_hint)
        form.addStretch(1)
        body.addLayout(form, 2)
        root.addLayout(body, 1)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.message_label)
        buttons = QHBoxLayout()
        self.ephemeral_btn = QPushButton(_tr("ui.sensor_lib.import_ephemeral"))
        self.ephemeral_btn.clicked.connect(self._apply_ephemeral_clicked)
        buttons.addWidget(self.ephemeral_btn)
        buttons.addStretch(1)
        self.save_btn = QPushButton(_tr("ui.sensor_lib.import_save"))
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(lambda: self.save(apply=False))
        buttons.addWidget(self.save_btn)
        self.save_apply_btn = QPushButton(_tr("ui.sensor_lib.import_save_apply", _0=""))
        self.save_apply_btn.setObjectName("mainAction")
        self.save_apply_btn.clicked.connect(lambda: self.save(apply=True))
        buttons.addWidget(self.save_apply_btn)
        self.cancel_btn = QPushButton(_tr("ui.sensor_lib.import_cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        root.addLayout(buttons)
        self.controller.message.connect(self._on_controller_message)

    def _make_method_combo(self) -> QComboBox:
        combo = QComboBox()
        combo.addItem(_tr("msg.25a3aba295f1"), "pchip")
        combo.addItem(_tr("msg.0198949a9ce5"), "linear")
        combo.currentIndexChanged.connect(self._method_changed)
        self.method_combo = combo
        return combo

    def _on_controller_message(self, level: str, text: str) -> None:
        # ZH: 只显示与应用/保存直接相关的最新消息；保存并应用失败的定制消息由 save() 设置。
        # EN: Only mirror the latest controller message; save() overrides it with the saved-but-apply-failed message.
        self._set_message(level, text)

    def _set_message(self, level: str, text: str) -> None:
        self.message_label.setText(text or "")
        self.message_label.setObjectName({"error": "badgeErr", "warn": "badgeWarn", "ok": "badgeOk"}.get(level, "small"))
        try:
            self.message_label.style().unpolish(self.message_label)
            self.message_label.style().polish(self.message_label)
        except Exception:
            pass

    def _name_edited(self, *_a) -> None:
        self._name_auto = False

    def _method_changed(self, *_a) -> None:
        if self.curve is not None:
            self.chart.set_data(self.curve.points, method=self.method_combo.currentData() or "pchip")

    def _reparse(self) -> None:
        self._unit_r_override = self.unit_r_combo.currentData() or ""
        self._unit_p_override = self.unit_p_combo.currentData() or ""
        self._parse()

    def _parse(self) -> bool:
        self.error_label.setText("")
        self.imp = None
        self.curve = None
        try:
            imp = calib.parse_calibration(
                self.path,
                resistance_unit=self._unit_r_override or None,
                pressure_unit=self._unit_p_override or None)
        except calib.UnitError as exc:
            self.error_label.setText(_tr("ui.sensor_lib.import_parse_failed", _0=str(exc)))
            self.unit_frame.setVisible(True)
            self.unit_hint.setText(_tr("ui.sensor_lib.import_unit_ambiguous") if exc.ambiguous
                                   else _tr("ui.sensor_lib.import_unit_unsupported"))
            self._clear_preview()
            return False
        except Exception as exc:
            self.error_label.setText(_tr("ui.sensor_lib.import_parse_failed", _0=str(exc)))
            self.unit_frame.setVisible(False)
            self._clear_preview()
            return False
        self.imp = imp
        self.curve = imp.curve
        self.unit_frame.setVisible(False)
        in_r = getattr(imp, "input_unit_r", "") or imp.curve.unit_r or "Ω"
        in_p = getattr(imp, "input_unit_p", "") or imp.curve.unit_p or "kPa"
        rlo, rhi = imp.curve.resistance_range()
        plo, phi = imp.curve.pressure_range()
        self.summary_label.setText(
            _tr("ui.sensor_lib.import_units_detected", _0=in_r, _1=in_p) + "\n" +
            _tr("ui.sensor_lib.import_points", _0=str(imp.curve.n), _1=rlo, _2=rhi, _3=plo, _4=phi) + "\n" +
            _tr("ui.sensor_lib.field_direction") + "：" + imp.curve.direction)
        if imp.warnings:
            self.warn_label.setText(_tr("ui.sensor_lib.import_warnings", _0="；".join(imp.warnings)))
        else:
            self.warn_label.setText("")
        _populate_points_table(self.points_table, imp.curve.points, limit=MAX_PREVIEW_ROWS)
        self.rows_note.setText(_tr("ui.sensor_lib.preview_more_rows", _0=str(MAX_PREVIEW_ROWS))
                               if imp.curve.n > MAX_PREVIEW_ROWS else "")
        self.chart.set_data(imp.curve.points, method=self.method_combo.currentData() or "pchip")
        if self._name_auto or not self.name_edit.text().strip():
            self.name_edit.setText(sl.suggest_device_name(imp.curve))
        self._update_buttons()
        return True

    def _clear_preview(self) -> None:
        self.summary_label.setText("")
        self.warn_label.setText("")
        self.chart.set_data([])
        self.points_table.setRowCount(0)
        self.rows_note.setText("")
        self._update_buttons()

    def _refresh_targets(self) -> None:
        targets = self.controller.editable_targets()
        self._target_tokens = {t.key: t.token for t in targets}
        self._target_labels = {t.key: t.display_label() for t in targets}
        current = self.target_combo.currentData() if self.target_combo.count() else None
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for target in targets:
            self.target_combo.addItem(target.display_label(), target.key)
        active = None
        try:
            active = self.controller.host.active_board_key()
        except Exception:
            active = None
        if not targets:
            self.target_combo.addItem(_tr("ui.sensor_lib.apply_no_target"), None)
            self.target_combo.setEnabled(False)
            self.target_hint.setText(_tr("ui.sensor_lib.import_no_board"))
        else:
            self.target_combo.setEnabled(True)
            idx = 0
            if current in self._target_tokens:
                idx = self.target_combo.findData(current)
            elif active in self._target_tokens:
                idx = self.target_combo.findData(active)
            self.target_combo.setCurrentIndex(max(0, idx))
            self.target_hint.setText("")
        self.target_combo.blockSignals(False)
        self._update_buttons()

    def _target_changed(self, *_a) -> None:
        self._update_buttons()

    def _target_key(self) -> str | None:
        data = self.target_combo.currentData() if self.target_combo.count() else None
        return str(data) if data else None

    def _update_buttons(self) -> None:
        ready = self.curve is not None
        target = self._target_key()
        self.save_btn.setEnabled(ready)
        self.save_apply_btn.setEnabled(ready and bool(target))
        self.ephemeral_btn.setEnabled(ready and bool(target))
        label = self._target_labels.get(target or "", "")
        self.save_apply_btn.setText(_tr("ui.sensor_lib.import_save_apply", _0=label) if label
                                    else _tr("ui.sensor_lib.import_save_apply", _0="—"))
        self.save_apply_btn.setToolTip("" if target else _tr("ui.sensor_lib.import_no_board"))
        self.ephemeral_btn.setToolTip("" if target else _tr("ui.sensor_lib.import_no_board"))

    def _apply_array(self) -> tuple[int | None, int | None]:
        return parse_array_text(self.array_edit.text())

    def save(self, *, apply: bool = False, conflict_choice: str | None = None) -> SaveResult:
        "ZH: 保存曲线（apply=True 时保存成功后明确应用到所选板卡）。 EN: Save the curve (with apply=True, explicitly apply it to the chosen board after saving)."
        if self.curve is None or self.imp is None:
            self._set_message("error", _tr("ui.sensor_lib.import_parse_failed", _0=self.error_label.text()))
            return SaveResult(ok=False, status="error", message=self.error_label.text())
        name = self.name_edit.text().strip()
        if not name:
            message = _tr("ui.sensor_lib.import_name_required")
            self._set_message("error", message)
            return SaveResult(ok=False, status="error", message=message)
        try:
            rows, cols = self._apply_array()
        except ValueError as exc:
            self._set_message("error", str(exc))
            return SaveResult(ok=False, status="error", message=str(exc))
        check = self.controller.check_curve(self.curve, name)
        choice = conflict_choice
        if choice is None:
            choice = self._prompt_conflict(check)
        if choice == "cancel":
            message = _tr("ui.sensor_lib.import_cancelled")
            self._set_message("info", message)
            return SaveResult(ok=False, status="cancelled", message=message)
        target_key = self._target_key() if apply else None
        token = self._target_tokens.get(target_key or "")
        target_device_id = None
        if choice == "new_version":
            if check.same_name_identical:
                target_device_id = check.same_name_identical[0]["device_id"]
            elif check.same_name_devices:
                target_device_id = check.same_name_devices[0].device_id
            elif check.identical:
                target_device_id = check.identical[0]["device_id"]
        method = self.method_combo.currentData() or "pchip"
        save = self.controller.save_curve(
            self.curve, name, method=method, model=self.model_edit.text().strip(),
            serial=self.serial_edit.text().strip(), tags=parse_tags_text(self.tags_edit.text()),
            notes=self.notes_edit.text().strip(), rows=rows, cols=cols,
            input_unit_r=getattr(self.imp, "input_unit_r", "") or None,
            input_unit_p=getattr(self.imp, "input_unit_p", "") or None,
            conflict_choice=choice, target_device_id=target_device_id, notify=False)
        self.save_result = save
        if not save.ok or save.device is None or save.revision is None:
            if save.status != "cancelled" and save.message:
                self._set_message("error", save.message)
            return save
        if apply and target_key:
            label = self._target_labels.get(target_key, target_key)
            apply_res = self.controller.apply(
                save.device.device_id, save.revision.revision_id, target_key,
                method=method, target_token=token, confirm=True, notify=False)
            self.apply_result = apply_res
            save.apply = apply_res
            if apply_res.ok:
                message = _tr("ui.sensor_lib.saved_and_applied", _0=apply_res.target_label,
                              _1=save.device.name, _2=save.revision.display_version)
                self._set_message("ok", message)
                self.controller._report("ok", message)
                self.accept()
                return save
            message = _tr("ui.sensor_lib.apply_saved_but_failed", _0=save.device.name,
                          _1=save.revision.display_version,
                          _2=_short_apply_error(apply_res.message))
            save.ok = False
            save.status = "saved_apply_failed"
            save.message = message
            self._set_message("warn", message)
            self.controller._report("warn", message)
            return save
        if save.status == "existing":
            message = _tr("ui.sensor_lib.import_same_content", _0=save.device.name,
                          _1=save.revision.display_version)
        else:
            message = _tr("ui.sensor_lib.saved_only", _0=save.device.name, _1=save.revision.display_version)
        save.message = message
        self._set_message("ok", message)
        self.controller._report("ok", message)
        self.accept()
        return save

    def _prompt_conflict(self, check: CurveImportCheck) -> str:
        if check.status == "identical":
            match = (check.same_name_identical or check.identical or [None])[0]
            if match is None:
                return "new"
            if self.controller.confirm(_tr("ui.sensor_lib.import_title"),
                                       _tr("ui.sensor_lib.import_same_content", _0=match["device_name"],
                                           _1=match["display_version"])):
                return "reuse"
            if self.controller.confirm(_tr("ui.sensor_lib.import_title"),
                                       _tr("ui.sensor_lib.import_same_content_new")):
                return "new"
            return "cancel"
        if check.status == "name_conflict":
            return _name_conflict_choice(self, check.name)
        return "new"

    def _apply_ephemeral_clicked(self) -> None:
        target_key = self._target_key()
        if target_key is None or self.curve is None:
            self._set_message("error", _tr("ui.sensor_lib.import_no_board"))
            return
        token = self._target_tokens.get(target_key)
        name = self.name_edit.text().strip() or sl.suggest_device_name(self.curve)
        res = self.controller.apply_ephemeral(
            self.curve, target_key, method=self.method_combo.currentData() or "pchip",
            target_token=token, confirm=True, display_name=name, notify=False)
        self.apply_result = res
        if res.ok:
            self._set_message("ok", res.message)
            self.controller._report("ok", res.message)
            self.accept()
        else:
            self._set_message("error", res.message)
            self.controller._report("error", res.message)

    def reject(self):
        if self.save_result is None and self.apply_result is None:
            # ZH: 取消导入对库与绑定均无副作用，仅记录提示。 EN: Cancelling an import has no library/binding side effects; only a hint.
            self.controller._report("info", _tr("ui.sensor_lib.import_cancelled"))
        super().reject()


class ImportDeviceDialog(QDialog):
    "ZH: 便携单器件 JSON 导入预览：同名/重复 UUID 先比较内容，绝不静默覆盖；可复用、新建或另存新修订。 EN: Portable single-device JSON import preview: compares content first for same name/duplicate UUID and never overwrites silently; reuse, create or append revision."

    def __init__(self, controller: LibraryController, path, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.path = str(path)
        self.preview: ImportPreview = controller.library.preview_import(self.path)
        self.outcome: ImportOutcome | None = None
        self.action = "cancel"
        self.setWindowTitle(_tr("ui.sensor_lib.json_import_title"))
        self.resize(620, 420)
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        title = QLabel(_tr("ui.sensor_lib.json_import_title"))
        title.setObjectName("heading")
        root.addWidget(title)
        self.file_label = QLabel(_tr("ui.sensor_lib.import_file") + "：" + Path(self.path).name)
        self.file_label.setObjectName("small")
        self.file_label.setWordWrap(True)
        root.addWidget(self.file_label)
        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        self.info_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.info_label, 1)
        name_caption = QLabel(_tr("ui.sensor_lib.json_import_name"))
        name_caption.setObjectName("small")
        root.addWidget(name_caption)
        self.name_edit = QLineEdit()
        root.addWidget(self.name_edit)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        root.addWidget(self.message_label)
        row = QHBoxLayout()
        row.addStretch(1)
        self.reuse_btn = QPushButton(_tr("ui.sensor_lib.json_import_reuse"))
        self.reuse_btn.clicked.connect(lambda: self.act("reuse"))
        row.addWidget(self.reuse_btn)
        self.new_version_btn = QPushButton(_tr("ui.sensor_lib.json_import_new_version"))
        self.new_version_btn.clicked.connect(lambda: self.act("new_version"))
        row.addWidget(self.new_version_btn)
        self.save_btn = QPushButton(_tr("ui.sensor_lib.json_import_save"))
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(lambda: self.act("new"))
        row.addWidget(self.save_btn)
        self.cancel_btn = QPushButton(_tr("ui.sensor_lib.import_cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        row.addWidget(self.cancel_btn)
        root.addLayout(row)
        self._render()

    def _render(self) -> None:
        preview = self.preview
        self.reuse_btn.setVisible(False)
        self.new_version_btn.setVisible(False)
        self.save_btn.setVisible(False)
        self.name_edit.setEnabled(False)
        if not preview.ok or preview.device is None:
            self.info_label.setText("\n".join(preview.errors or [_tr("ui.sensor_lib.json_import_failed", _0="")]))
            self.info_label.setObjectName("badgeErr")
            return
        dev = preview.device
        self.name_edit.setText(dev.name)
        revs = "；".join(f"{r.display_version} ({r.n_points} 点)" for r in dev.revisions)
        lines = [
            _tr("ui.sensor_lib.json_import_revisions", _0=str(len(dev.revisions)), _1=revs),
            (_tr("ui.sensor_lib.field_units") + "：" + f"{dev.revisions[0].input_unit_r} → Ω；{dev.revisions[0].input_unit_p} → kPa") if dev.revisions else (_tr("ui.sensor_lib.field_units") + "：" + _tr("ui.sensor_lib.revision_missing")),
        ]
        if preview.status == "new":
            self.info_label.setText("\n".join(lines + [_tr("ui.sensor_lib.json_import_status_new")]))
            self.save_btn.setVisible(True)
            self.name_edit.setEnabled(True)
        elif preview.status == "identical":
            self.info_label.setText("\n".join(lines + [
                _tr("ui.sensor_lib.json_import_status_identical", _0=preview.existing_device.name if preview.existing_device else "")]))
            self.reuse_btn.setVisible(True)
            self.save_btn.setVisible(True)
            self.save_btn.setText(_tr("ui.sensor_lib.json_import_new"))
            self.name_edit.setEnabled(True)
        elif preview.status == "duplicate_id_diff":
            self.info_label.setText("\n".join(lines + [
                _tr("ui.sensor_lib.json_import_status_dup", _0=preview.existing_device.name if preview.existing_device else "")]))
            self.save_btn.setVisible(True)
            self.save_btn.setText(_tr("ui.sensor_lib.json_import_new"))
            self.name_edit.setEnabled(True)
        elif preview.status == "same_name_same_data":
            self.info_label.setText("\n".join(lines + [
                _tr("ui.sensor_lib.json_import_status_same_name_same",
                    _0=preview.existing_device.name if preview.existing_device else "")]))
            self.reuse_btn.setVisible(True)
            self.save_btn.setVisible(True)
            self.save_btn.setText(_tr("ui.sensor_lib.json_import_new"))
            self.new_version_btn.setVisible(True)
            self.name_edit.setEnabled(True)
        elif preview.status == "same_name_diff":
            names = "、".join(d.name for d in preview.same_name_devices[:3])
            self.info_label.setText("\n".join(lines + [
                _tr("ui.sensor_lib.json_import_status_same_name_diff", _0=names)]))
            self.save_btn.setVisible(True)
            self.save_btn.setText(_tr("ui.sensor_lib.json_import_new"))
            self.new_version_btn.setVisible(True)
            self.name_edit.setEnabled(True)
        else:
            self.info_label.setText("\n".join(lines + [str(preview.status)]))

    def _set_message(self, level: str, text: str) -> None:
        self.message_label.setText(text or "")
        self.message_label.setObjectName({"error": "badgeErr", "warn": "badgeWarn", "ok": "badgeOk"}.get(level, "small"))

    def act(self, action: str, *, name: str | None = None, notify: bool = True) -> ImportOutcome | None:
        "ZH: 执行导入处置：reuse/new/new_id/new_version/cancel。 EN: Execute import resolution: reuse/new/new_id/new_version/cancel."
        self.action = action
        if action == "cancel":
            return None
        preview = self.preview
        if not preview.ok or preview.device is None:
            message = "\n".join(preview.errors or [_tr("ui.sensor_lib.json_import_failed", _0="")])
            self._set_message("error", message)
            return None
        new_name = (name if name is not None else self.name_edit.text()).strip() or preview.device.name
        mode = "new"
        allow_same = False
        target_id = None
        if action == "reuse":
            mode = "reuse"
        elif action in ("new", "new_id"):
            mode = "new_id" if (action == "new_id" or preview.status != "new" or new_name != preview.device.name) else "new"
            if preview.status in ("identical", "duplicate_id_diff", "same_name_same_data", "same_name_diff"):
                mode = "new_id"
            allow_same = True
        elif action in ("new_version", "merge", "new_revision"):
            mode = "new_version"
            if preview.status == "duplicate_id_diff":
                target_id = preview.existing_device_id
            elif preview.status == "same_name_same_data":
                target_id = preview.existing_device_id
            elif preview.status == "same_name_diff":
                target_id = preview.same_name_devices[0].device_id if preview.same_name_devices else None
            else:
                target_id = preview.existing_device_id or (preview.same_name_devices[0].device_id if preview.same_name_devices else None)
        try:
            outcome = self.controller.import_device(
                self.path, mode=mode, target_device_id=target_id, new_name=new_name,
                allow_same_name=allow_same, notify=notify)
        except Exception as exc:
            self._set_message("error", _tr("ui.sensor_lib.json_import_failed", _0=str(exc)))
            return None
        self.outcome = outcome
        if outcome.device is not None:
            self.name_edit.setText(outcome.device.name)
        self.accept()
        return outcome


class NewRevisionDialog(QDialog):
    "ZH: 新修订对话框：可修改点或默认方法，生成独立修订并保留旧版本。 EN: New-revision dialog: change points or the default method, create an independent revision while keeping old versions."

    def __init__(self, view: "SensorLibraryView", device: Device, base: Revision, parent=None):
        super().__init__(parent)
        self.view = view
        self.device = device
        self.base = base
        self.commit_result: dict | None = None
        self.setWindowTitle(_tr("ui.sensor_lib.new_revision_title"))
        self.resize(620, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        title = QLabel(_tr("ui.sensor_lib.new_revision_title"))
        title.setObjectName("heading")
        root.addWidget(title)
        base_label = QLabel(_tr("ui.sensor_lib.new_revision_base", _0=f"{base.display_version}（{base.n_points} 点）"))
        base_label.setObjectName("small")
        root.addWidget(base_label)
        hint = QLabel(_tr("ui.sensor_lib.new_revision_hint"))
        hint.setObjectName("tiny")
        hint.setWordWrap(True)
        root.addWidget(hint)
        row = QHBoxLayout()
        row.addWidget(QLabel(_tr("ui.sensor_lib.new_revision_version")))
        self.version_edit = QLineEdit()
        self.version_edit.setPlaceholderText(_tr("ui.sensor_lib.new_revision_version_auto"))
        row.addWidget(self.version_edit, 1)
        row.addWidget(QLabel(_tr("ui.sensor_lib.new_revision_method")))
        self.method_combo = QComboBox()
        self.method_combo.addItem(_tr("msg.25a3aba295f1"), "pchip")
        self.method_combo.addItem(_tr("msg.0198949a9ce5"), "linear")
        self.method_combo.setCurrentIndex(0 if base.method == "pchip" else 1)
        row.addWidget(self.method_combo)
        root.addLayout(row)
        cap = QLabel(_tr("ui.sensor_lib.new_revision_points"))
        cap.setObjectName("small")
        root.addWidget(cap)
        self.points_edit = QPlainTextEdit()
        self.points_edit.setPlainText(points_to_text(base.points))
        self.points_edit.setMinimumHeight(180)
        root.addWidget(self.points_edit, 1)
        cap2 = QLabel(_tr("ui.sensor_lib.new_revision_notes"))
        cap2.setObjectName("small")
        root.addWidget(cap2)
        self.notes_edit = QLineEdit(base.notes)
        root.addWidget(self.notes_edit)
        self.set_default_check = QCheckBox(_tr("ui.sensor_lib.new_revision_set_default"))
        root.addWidget(self.set_default_check)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        root.addWidget(self.message_label)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.save_btn = QPushButton(_tr("ui.sensor_lib.new_revision_save"))
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.commit)
        buttons.addWidget(self.save_btn)
        self.cancel_btn = QPushButton(_tr("ui.sensor_lib.import_cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        root.addLayout(buttons)

    def values(self) -> dict:
        return {"display_version": self.version_edit.text().strip() or None,
                "method": self.method_combo.currentData() or "pchip",
                "points": parse_points_text(self.points_edit.toPlainText()),
                "notes": self.notes_edit.text().strip(),
                "set_default": self.set_default_check.isChecked()}

    def commit(self) -> dict | None:
        try:
            values = self.values()
        except ValueError as exc:
            self.message_label.setText(str(exc))
            return None
        res = self.view.commit_new_revision(
            display_version=values["display_version"], method=values["method"],
            points=values["points"], notes=values["notes"],
            set_default=values["set_default"], base_revision_id=self.base.revision_id)
        self.commit_result = res
        if res.get("ok"):
            self.accept()
        else:
            self.message_label.setText(res.get("message", ""))
        return res


class SaveBindingDialog(QDialog):
    "ZH: 把当前已绑定曲线另存为库中器件（录制/回放时也允许，仅入库不改变绑定）。 EN: Save the currently bound curve as a library device (allowed during recording/playback; stores only, never changes the binding)."

    def __init__(self, controller: LibraryController, target: BoardTarget, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.target = target
        self.snapshot = dict(target.binding or {})
        self.save_result: SaveResult | None = None
        self.setWindowTitle(_tr("ui.sensor_lib.save_current_title"))
        self.resize(520, 360)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        title = QLabel(_tr("ui.sensor_lib.save_current_title"))
        title.setObjectName("heading")
        root.addWidget(title)
        snap = self.snapshot
        info = (_tr("ui.sensor_lib.binding_summary", _0=str(snap.get("sensor_id") or snap.get("device_name") or "—"),
                    _1=str(snap.get("version") or "—"), _2=str(len(snap.get("points") or [])),
                    _3=_method_label(snap.get("method"))))
        info_label = QLabel(info)
        info_label.setWordWrap(True)
        info_label.setObjectName("small")
        root.addWidget(info_label)
        hint = QLabel(_tr("ui.sensor_lib.save_current_hint"))
        hint.setWordWrap(True)
        hint.setObjectName("tiny")
        root.addWidget(hint)
        def add_field(caption, widget):
            lab = QLabel(caption); lab.setObjectName("small")
            root.addWidget(lab); root.addWidget(widget)
        self.name_edit = QLineEdit()
        default_name = str(snap.get("device_name") or "").strip()
        if not default_name:
            default_name = _tr("ui.sensor_lib.save_current_default_name")
        self.name_edit.setText(default_name)
        add_field(_tr("ui.sensor_lib.save_current_name"), self.name_edit)
        self.model_edit = QLineEdit()
        add_field(_tr("ui.sensor_lib.import_model"), self.model_edit)
        self.notes_edit = QLineEdit(str(snap.get("notes") or ""))
        add_field(_tr("ui.sensor_lib.import_notes"), self.notes_edit)
        root.addStretch(1)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        root.addWidget(self.message_label)
        row = QHBoxLayout()
        row.addStretch(1)
        self.save_btn = QPushButton(_tr("ui.sensor_lib.import_save"))
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save)
        row.addWidget(self.save_btn)
        self.cancel_btn = QPushButton(_tr("ui.sensor_lib.import_cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        row.addWidget(self.cancel_btn)
        root.addLayout(row)

    def save(self, *, conflict_choice: str | None = None) -> SaveResult:
        name = self.name_edit.text().strip()
        if not name:
            self.message_label.setText(_tr("ui.sensor_lib.import_name_required"))
            return SaveResult(ok=False, status="error", message=self.message_label.text())
        try:
            curve = _curve_from_snapshot(self.snapshot)
        except Exception as exc:
            self.message_label.setText(_tr("ui.sensor_lib.save_current_failed", _0=str(exc)))
            return SaveResult(ok=False, status="error", message=self.message_label.text())
        check = self.controller.check_curve(curve, name)
        choice = conflict_choice
        if choice is None:
            if check.status == "identical":
                choice = "reuse"
            elif check.status == "name_conflict":
                choice = _name_conflict_choice(self, name)
            else:
                choice = "new"
        if choice == "cancel":
            self.message_label.setText(_tr("ui.sensor_lib.cancelled"))
            return SaveResult(ok=False, status="cancelled", message=self.message_label.text())
        result = self.controller.save_snapshot(
            self.snapshot, name, method=str(self.snapshot.get("method") or "pchip"),
            model=self.model_edit.text().strip(), notes=self.notes_edit.text().strip(),
            conflict_choice=choice, notify=False)
        self.save_result = result
        if result.ok and result.device is not None and result.revision is not None:
            if result.status == "existing":
                message = _tr("ui.sensor_lib.save_current_existing", _0=result.device.name,
                              _1=result.revision.display_version)
            else:
                message = _tr("ui.sensor_lib.save_current_ok", _0=result.device.name,
                              _1=result.revision.display_version)
            result.message = message
            self.message_label.setText(message)
            self.controller._report("ok", message)
            self.accept()
            return result
        message = result.message or _tr("ui.sensor_lib.save_current_failed", _0="")
        self.message_label.setText(message)
        return result


class ExampleDialog(QDialog):
    "ZH: 示例曲线预览：明确标注示例/非实测，不写库、不绑定，也不冒充内置真实标定。 EN: Example curve preview: clearly labelled sample/non-measured, never writes the library, binds nothing, and never pretends to be real calibration."

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("ui.sensor_lib.example_title"))
        self.resize(620, 520)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        title = QLabel(_tr("ui.sensor_lib.example_title"))
        title.setObjectName("heading")
        root.addWidget(title)
        banner = QLabel(_tr("ui.sensor_lib.example_banner"))
        banner.setObjectName("badgeWarn")
        banner.setWordWrap(True)
        root.addWidget(banner)
        self.chart = CurveChart()
        self.chart.setMinimumHeight(220)
        self.chart.set_data(EXAMPLE_POINTS, method="pchip")
        root.addWidget(self.chart, 1)
        info = QLabel(_tr("ui.sensor_lib.example_info"))
        info.setObjectName("small")
        info.setWordWrap(True)
        root.addWidget(info)
        row = QHBoxLayout()
        row.addStretch(1)
        close_btn = QPushButton(_tr("ui.sensor_lib.example_close"))
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        root.addLayout(row)


# --------------------------------------------------------------------------- current binding card | ZH: 当前绑定卡片
class CurrentBindingCard(QFrame):
    browseRequested = Signal()

    def __init__(self, controller: LibraryController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("card")
        self._build()
        self.controller.targetsChanged.connect(self.refresh)
        self.controller.changed.connect(self.refresh)
        self.controller.message.connect(self._on_message)
        self.refresh()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        head = QHBoxLayout()
        self.title_label = QLabel(_tr("ui.sensor_lib.current_binding"))
        self.title_label.setObjectName("summary")
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.browse_btn = QPushButton(_tr("ui.sensor_lib.choose_device"))
        self.browse_btn.setObjectName("link")
        self.browse_btn.clicked.connect(self.browseRequested.emit)
        head.addWidget(self.browse_btn)
        root.addLayout(head)
        self.board_label = QLabel("")
        self.board_label.setObjectName("small")
        self.board_label.setWordWrap(True)
        root.addWidget(self.board_label)
        self.binding_label = QLabel("")
        self.binding_label.setWordWrap(True)
        self.binding_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.binding_label)
        self.lock_label = QLabel("")
        self.lock_label.setObjectName("badgeWarn")
        self.lock_label.setWordWrap(True)
        self.lock_label.setVisible(False)
        root.addWidget(self.lock_label)
        self.last_used_label = QLabel("")
        self.last_used_label.setObjectName("small")
        self.last_used_label.setWordWrap(True)
        self.last_used_label.setVisible(False)
        root.addWidget(self.last_used_label)
        row = QHBoxLayout()
        self.follow_btn = QPushButton(_tr("ui.sensor_lib.last_used_confirm"))
        self.follow_btn.clicked.connect(self.follow_last_used)
        self.follow_btn.setVisible(False)
        row.addWidget(self.follow_btn)
        self.unbind_btn = QPushButton(_tr("ui.sensor_lib.unbind"))
        self.unbind_btn.clicked.connect(self.unbind_active)
        row.addWidget(self.unbind_btn)
        self.save_btn = QPushButton(_tr("ui.sensor_lib.save_current"))
        self.save_btn.clicked.connect(self.save_binding_dialog)
        row.addWidget(self.save_btn)
        row.addStretch(1)
        root.addLayout(row)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        root.addWidget(self.message_label)

    def _on_message(self, level: str, text: str) -> None:
        self.message_label.setText(text or "")
        self.message_label.setObjectName({"error": "badgeErr", "warn": "badgeWarn", "ok": "badgeOk"}.get(level, "small"))
        try:
            self.message_label.style().unpolish(self.message_label)
            self.message_label.style().polish(self.message_label)
        except Exception:
            pass

    def _set_message(self, level: str, text: str) -> None:
        self._on_message(level, text)

    def active_target(self) -> BoardTarget | None:
        return self.controller.active_target()

    def _binding_lines(self, target: BoardTarget) -> list[str]:
        snap = target.binding
        lines: list[str] = []
        if isinstance(snap, Mapping) and snap:
            sensor = str(snap.get("sensor_id") or snap.get("device_name") or "—")
            version = str(snap.get("version") or "—")
            points = len(snap.get("points") or [])
            method = str(snap.get("method") or "pchip")
            lines.append(_tr("ui.sensor_lib.binding_summary", _0=sensor, _1=version, _2=str(points),
                             _3=_method_label(method)))
            dev, rev = self.controller.binding_lookup(snap)
            if snap.get("device_id"):
                if dev is not None and rev is not None:
                    suffix = (" · " + _tr("ui.sensor_lib.badge_archived")) if dev.archived else ""
                    lines.append(_tr("ui.sensor_lib.binding_library_ref", _0=dev.name,
                                     _1=rev.display_version) + suffix)
                else:
                    lines.append(_tr("ui.sensor_lib.binding_library_missing"))
            else:
                lines.append(_tr("ui.sensor_lib.binding_ephemeral"))
            if snap.get("source"):
                # ZH: 仅显示来源文件名，不在界面暴露旧快照里的用户目录。 EN: Show only the source file name; never expose user directories from older snapshots in the UI.
                lines.append(_tr("ui.sensor_lib.field_source") + "：" + sl._basename(snap.get("source")))
        else:
            lines.append(_tr("ui.sensor_lib.binding_unbound"))
        return lines

    def refresh(self) -> None:
        target = self.active_target()
        if target is None:
            self.board_label.setText(_tr("ui.sensor_lib.binding_no_board"))
            self.binding_label.setText(_tr("ui.sensor_lib.binding_unbound"))
            self.lock_label.setVisible(False)
            self.last_used_label.setVisible(False)
            self.follow_btn.setVisible(False)
            self.unbind_btn.setEnabled(False)
            self.save_btn.setEnabled(False)
            return
        self.board_label.setText(_tr("ui.sensor_lib.binding_board", _0=target.display_label()))
        self.binding_label.setText("\n".join(self._binding_lines(target)))
        locked = bool(target.locked_reason)
        self.lock_label.setVisible(locked)
        if locked:
            self.lock_label.setText(_tr("ui.sensor_lib.locked", _0=target.locked_reason))
        has_binding = isinstance(target.binding, Mapping) and bool(target.binding)
        self.unbind_btn.setEnabled(bool(has_binding) and not locked and target.connected)
        self.save_btn.setEnabled(bool(has_binding))
        hint = None
        if not has_binding:
            # ZH: 即使锁定也显示上次使用（按钮禁用并显示锁定原因），但绝不自动应用。
            # EN: Show last-used even when locked (button disabled with the lock reason), still never auto-applied.
            hint = self.controller.last_used_for(target)
        if hint is not None and hint.get("device") is not None and hint.get("revision") is not None:
            dev = hint["device"]; rev = hint["revision"]; ref = hint["ref"]
            self.last_used_label.setVisible(True)
            self.last_used_label.setText(
                _tr("ui.sensor_lib.last_used", _0=dev.name, _1=rev.display_version) + "\n" +
                _tr("ui.sensor_lib.last_used_note"))
            self.follow_btn.setVisible(True)
            self.follow_btn.setEnabled(target.connected and not locked)
            self.follow_btn.setProperty("device_id", dev.device_id)
            self.follow_btn.setProperty("revision_id", rev.revision_id)
            self.follow_btn.setProperty("scope", target.scope())
        elif hint is not None:
            self.last_used_label.setVisible(True)
            self.last_used_label.setText(_tr("ui.sensor_lib.last_used_missing"))
            self.follow_btn.setVisible(False)
        else:
            self.last_used_label.setVisible(False)
            self.follow_btn.setVisible(False)

    def follow_last_used(self) -> ApplyResult | None:
        "ZH: 明确确认沿用上次选择（不自动应用）。 EN: Explicitly confirm the last-used choice (never automatic)."
        target = self.active_target()
        if target is None:
            return None
        hint = self.controller.last_used_for(target)
        if hint is None or hint.get("device") is None or hint.get("revision") is None:
            self._set_message("warn", _tr("ui.sensor_lib.last_used_missing"))
            return None
        dev = hint["device"]; rev = hint["revision"]
        res = self.controller.apply(dev.device_id, rev.revision_id, target.key,
                                    target_token=target.token, confirm=True, notify=True)
        self._set_message("ok" if res.ok else ("info" if not res.message else "error"), res.message)
        self.refresh()
        return res

    def unbind_active(self) -> dict:
        target = self.active_target()
        if target is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.binding_no_board")}
        res = self.controller.unbind(target.key, confirm=True, notify=True)
        self._set_message("ok" if res.get("ok") else "error", res.get("message", ""))
        self.refresh()
        return res

    def save_binding_dialog(self) -> SaveBindingDialog | None:
        target = self.active_target()
        if target is None or not isinstance(target.binding, Mapping) or not target.binding:
            self._set_message("warn", _tr("ui.sensor_lib.save_current_no_binding"))
            return None
        dlg = SaveBindingDialog(self.controller, target, self)
        return dlg

    def save_binding(self, *, name: str | None = None, conflict_choice: str | None = "new",
                     model: str = "", notes: str | None = None) -> SaveResult | None:
        "ZH: 测试/脚本入口：直接另存当前绑定曲线。 EN: Test/script entry: save the bound curve directly."
        dlg = self.save_binding_dialog()
        if dlg is None:
            return None
        if name is not None:
            dlg.name_edit.setText(name)
        dlg.model_edit.setText(model)
        if notes is not None:
            dlg.notes_edit.setText(notes)
        return dlg.save(conflict_choice=conflict_choice)

    def retranslate_ui(self) -> None:
        self.title_label.setText(_tr("ui.sensor_lib.current_binding"))
        self.browse_btn.setText(_tr("ui.sensor_lib.choose_device"))
        self.follow_btn.setText(_tr("ui.sensor_lib.last_used_confirm"))
        self.unbind_btn.setText(_tr("ui.sensor_lib.unbind"))
        self.save_btn.setText(_tr("ui.sensor_lib.save_current"))
        self.refresh()


# --------------------------------------------------------------------------- library view | ZH: 库管理页
class SensorLibraryView(QWidget):
    "ZH: 传感器库管理页：宽屏左侧搜索/列表 + 右侧详情；窄屏列表→详情→返回；点击条目只预览不绑定。 EN: Sensor-library page: wide = search/list + detail; narrow = list -> detail -> back; selecting only previews, never binds."

    def __init__(self, controller: LibraryController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.library = controller.library
        self._selected_device_id: str | None = None
        self._selected_revision_id: str | None = None
        self._detail_open = False
        self._narrow = False
        self._filter_mode = "all"
        self._filling = False
        self._search_cache: dict = {}
        self._search_cache_hits = 0
        self._search_cache_misses = 0
        self._scroll_positions: dict = {}
        self._active_filter_key: tuple | None = None
        self._target_tokens: dict[str, str] = {}
        self._target_labels: dict[str, str] = {}
        self._last_scroll = 0
        self._last_estimate = None
        self._message_level = "info"
        self._preview_rows_limit = MAX_PREVIEW_ROWS
        self._build()
        self._connect()
        try:
            self.library.reload()
        except Exception:
            pass
        self.refresh(False)
        # ZH: 首次加载若跳过损坏/非法器件，明确告知数量，其他器件仍可用。
        # EN: On first load, report the number of corrupt/invalid devices skipped while others stay usable.
        problems = self.library.problems
        if problems:
            self._set_message("warn", _tr("ui.sensor_lib.problems", _0=str(len(problems))))
            self.message_label.setToolTip("\n".join(p.file_name + ": " + p.error for p in problems))

    # ---------------------------------------------------------------- build
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        head = QHBoxLayout()
        self.title_label = QLabel(_tr("ui.sensor_lib.title"))
        self.title_label.setObjectName("heading")
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.refresh_btn = QPushButton(_tr("ui.sensor_lib.refresh"))
        self.refresh_btn.clicked.connect(self.reload_library)
        head.addWidget(self.refresh_btn)
        self.import_curve_btn = QPushButton(_tr("ui.sensor_lib.import_curve"))
        self.import_curve_btn.clicked.connect(self._import_curve_clicked)
        head.addWidget(self.import_curve_btn)
        self.import_device_btn = QPushButton(_tr("ui.sensor_lib.import_device"))
        self.import_device_btn.clicked.connect(self._import_device_clicked)
        head.addWidget(self.import_device_btn)
        root.addLayout(head)
        self.outer_stack = QStackedWidget()
        root.addWidget(self.outer_stack, 1)
        # empty page
        self.empty_page = QWidget()
        ev = QVBoxLayout(self.empty_page)
        ev.addStretch(1)
        self.empty_title = QLabel(_tr("ui.sensor_lib.empty_title"))
        self.empty_title.setObjectName("heading")
        self.empty_title.setAlignment(Qt.AlignCenter)
        ev.addWidget(self.empty_title)
        self.empty_hint = QLabel(_tr("ui.sensor_lib.empty_hint"))
        self.empty_hint.setObjectName("small")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAlignment(Qt.AlignCenter)
        ev.addWidget(self.empty_hint)
        erow = QHBoxLayout()
        erow.addStretch(1)
        self.empty_import_btn = QPushButton(_tr("ui.sensor_lib.import_curve"))
        self.empty_import_btn.setObjectName("primary")
        self.empty_import_btn.clicked.connect(self._import_curve_clicked)
        erow.addWidget(self.empty_import_btn)
        self.empty_device_btn = QPushButton(_tr("ui.sensor_lib.import_device"))
        self.empty_device_btn.clicked.connect(self._import_device_clicked)
        erow.addWidget(self.empty_device_btn)
        self.example_btn = QPushButton(_tr("ui.sensor_lib.view_example"))
        self.example_btn.clicked.connect(self.show_example)
        erow.addWidget(self.example_btn)
        erow.addStretch(1)
        ev.addLayout(erow)
        self.empty_note = QLabel(_tr("ui.sensor_lib.empty_example_note"))
        self.empty_note.setObjectName("tiny")
        self.empty_note.setAlignment(Qt.AlignCenter)
        self.empty_note.setWordWrap(True)
        ev.addWidget(self.empty_note)
        ev.addStretch(1)
        self.outer_stack.addWidget(self.empty_page)
        # content page
        self.content_page = QWidget()
        cv = QHBoxLayout(self.content_page)
        cv.setContentsMargins(0, 4, 0, 0)
        cv.setSpacing(8)
        # left pane
        self.left_pane = QWidget()
        lv = QVBoxLayout(self.left_pane)
        lv.setContentsMargins(0, 0, 0, 0)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(_tr("ui.sensor_lib.search_placeholder"))
        self.search_edit.setClearButtonEnabled(True)
        lv.addWidget(self.search_edit)
        frow = QHBoxLayout()
        self.filter_combo = QComboBox()
        for label, mode in ((_tr("ui.sensor_lib.filter_all"), "all"),
                            (_tr("ui.sensor_lib.filter_recent"), "recent"),
                            (_tr("ui.sensor_lib.filter_favorites"), "favorites")):
            self.filter_combo.addItem(label, mode)
        frow.addWidget(self.filter_combo)
        self.archived_check = QCheckBox(_tr("ui.sensor_lib.show_archived"))
        frow.addWidget(self.archived_check)
        frow.addStretch(1)
        lv.addLayout(frow)
        self.list_count_label = QLabel("")
        self.list_count_label.setObjectName("tiny")
        lv.addWidget(self.list_count_label)
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("sensorLibraryList")
        self.list_widget.setUniformItemSizes(False)
        self.list_widget.setWordWrap(True)
        self.list_widget.setMinimumWidth(210)
        lv.addWidget(self.list_widget, 1)
        self.list_empty_label = QLabel(_tr("ui.sensor_lib.list_empty"))
        self.list_empty_label.setObjectName("small")
        self.list_empty_label.setWordWrap(True)
        self.list_empty_label.setVisible(False)
        lv.addWidget(self.list_empty_label)
        cv.addWidget(self.left_pane, 2)
        # detail pane
        self.detail_pane = QWidget()
        dv = QVBoxLayout(self.detail_pane)
        dv.setContentsMargins(0, 0, 0, 0)
        self.back_btn = QPushButton(_tr("ui.sensor_lib.back"))
        self.back_btn.setObjectName("link")
        self.back_btn.clicked.connect(self.back_to_list)
        self.back_btn.setVisible(False)
        dv.addWidget(self.back_btn)
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.NoFrame)
        self.detail_scroll.setObjectName("sensorLibraryDetailScroll")
        self.detail_body = QWidget()
        self.detail_scroll.setWidget(self.detail_body)
        dv.addWidget(self.detail_scroll, 1)
        self.detail_placeholder = QLabel(_tr("ui.sensor_lib.detail_no_selection"))
        self.detail_placeholder.setObjectName("small")
        self.detail_placeholder.setAlignment(Qt.AlignCenter)
        self.detail_placeholder.setWordWrap(True)
        dv.addWidget(self.detail_placeholder, 1)
        cv.addWidget(self.detail_pane, 3)
        self.outer_stack.addWidget(self.content_page)
        self._build_detail()
        self.detail_body.setVisible(False)
        self.detail_scroll.setVisible(False)

    def _build_detail(self):
        v = QVBoxLayout(self.detail_body)
        v.setContentsMargins(6, 2, 8, 6)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.detail_title = QLabel("")
        self.detail_title.setObjectName("heading")
        self.detail_title.setWordWrap(True)
        top.addWidget(self.detail_title, 1)
        self.favorite_btn = QPushButton(_tr("ui.sensor_lib.favorite_add"))
        self.favorite_btn.clicked.connect(self.toggle_favorite)
        top.addWidget(self.favorite_btn)
        v.addLayout(top)
        self.detail_badges = QLabel("")
        self.detail_badges.setObjectName("small")
        self.detail_badges.setWordWrap(True)
        v.addWidget(self.detail_badges)
        arow = QHBoxLayout()
        self.rename_btn = QPushButton(_tr("ui.sensor_lib.rename"))
        self.rename_btn.clicked.connect(lambda: self.rename_selected())
        arow.addWidget(self.rename_btn)
        self.duplicate_btn = QPushButton(_tr("ui.sensor_lib.duplicate"))
        self.duplicate_btn.clicked.connect(lambda: self.duplicate_selected())
        arow.addWidget(self.duplicate_btn)
        self.archive_btn = QPushButton(_tr("ui.sensor_lib.archive"))
        self.archive_btn.clicked.connect(self.archive_selected)
        arow.addWidget(self.archive_btn)
        self.delete_btn = QPushButton(_tr("ui.sensor_lib.delete"))
        self.delete_btn.clicked.connect(self.delete_selected)
        arow.addWidget(self.delete_btn)
        arow.addStretch(1)
        v.addLayout(arow)
        self.detail_info = QLabel("")
        self.detail_info.setObjectName("small")
        self.detail_info.setWordWrap(True)
        self.detail_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.detail_info)
        # revision row
        rrow = QHBoxLayout()
        self.revision_label = QLabel(_tr("ui.sensor_lib.revision_label"))
        rrow.addWidget(self.revision_label)
        self.revision_combo = QComboBox()
        self.revision_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        rrow.addWidget(self.revision_combo, 1)
        self.set_default_btn = QPushButton(_tr("ui.sensor_lib.set_default"))
        self.set_default_btn.clicked.connect(self.set_default_selected)
        rrow.addWidget(self.set_default_btn)
        self.new_revision_btn = QPushButton(_tr("ui.sensor_lib.new_revision"))
        self.new_revision_btn.clicked.connect(self._new_revision_clicked)
        rrow.addWidget(self.new_revision_btn)
        self.export_btn = QPushButton(_tr("ui.sensor_lib.export"))
        self.export_btn.clicked.connect(lambda: self.export_selected())
        rrow.addWidget(self.export_btn)
        self.export_csv_btn = QPushButton(_tr("ui.sensor_lib.export_csv"))
        self.export_csv_btn.clicked.connect(lambda: self.export_csv_selected())
        rrow.addWidget(self.export_csv_btn)
        v.addLayout(rrow)
        self.revision_info = QLabel("")
        self.revision_info.setObjectName("small")
        self.revision_info.setWordWrap(True)
        self.revision_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.revision_info)
        # chart row
        crow = QHBoxLayout()
        self.chart_title = QLabel(_tr("ui.sensor_lib.chart_title"))
        self.chart_title.setObjectName("summary")
        crow.addWidget(self.chart_title)
        crow.addStretch(1)
        self.log_check = QCheckBox(_tr("ui.sensor_lib.chart_log_x"))
        self.log_check.toggled.connect(self._log_toggled)
        crow.addWidget(self.log_check)
        v.addLayout(crow)
        self.chart = CurveChart()
        self.chart.setMinimumHeight(190)
        v.addWidget(self.chart)
        self.points_table = QTableWidget()
        _populate_points_table(self.points_table, [])
        v.addWidget(self.points_table)
        # estimate
        erow = QHBoxLayout()
        self.estimate_title = QLabel(_tr("ui.sensor_lib.estimate_title"))
        self.estimate_title.setObjectName("summary")
        erow.addWidget(self.estimate_title)
        self.estimate_input_label = QLabel(_tr("ui.sensor_lib.estimate_input"))
        erow.addWidget(self.estimate_input_label)
        self.estimate_spin = QDoubleSpinBox()
        self.estimate_spin.setDecimals(3)
        self.estimate_spin.setRange(0.001, 1_000_000_000.0)
        self.estimate_spin.setValue(ESTIMATE_DEFAULT_OHM)
        self.estimate_spin.setSingleStep(100.0)
        self.estimate_spin.setMinimumWidth(130)
        self.estimate_spin.valueChanged.connect(self._estimate_changed)
        erow.addWidget(self.estimate_spin)
        self.estimate_btn = QPushButton(_tr("ui.sensor_lib.estimate_button"))
        self.estimate_btn.clicked.connect(self._update_estimate)
        erow.addWidget(self.estimate_btn)
        self.estimate_result = QLabel("")
        self.estimate_result.setObjectName("badge")
        self.estimate_result.setWordWrap(True)
        self.estimate_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        erow.addWidget(self.estimate_result, 1)
        v.addLayout(erow)
        self.estimate_note = QLabel("")
        self.estimate_note.setObjectName("tiny")
        self.estimate_note.setWordWrap(True)
        v.addWidget(self.estimate_note)
        # apply row
        aprow = QHBoxLayout()
        self.apply_target_label = QLabel(_tr("ui.sensor_lib.apply_target"))
        aprow.addWidget(self.apply_target_label)
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(160)
        self.target_combo.currentIndexChanged.connect(self._apply_target_changed)
        aprow.addWidget(self.target_combo)
        self.apply_btn = QPushButton(_tr("ui.sensor_lib.apply_to_board"))
        self.apply_btn.setObjectName("mainAction")
        self.apply_btn.clicked.connect(self.apply_selected)
        aprow.addWidget(self.apply_btn)
        self.lock_hint = QLabel("")
        self.lock_hint.setObjectName("badgeWarn")
        self.lock_hint.setWordWrap(True)
        aprow.addWidget(self.lock_hint, 1)
        v.addLayout(aprow)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.message_label)
        v.addStretch(1)

    def _connect(self):
        self.search_edit.textChanged.connect(self._search_changed)
        self.filter_combo.currentIndexChanged.connect(self._filter_changed)
        self.archived_check.toggled.connect(self._filter_changed)
        self.list_widget.currentItemChanged.connect(self._list_selection_changed)
        self.list_widget.itemClicked.connect(self._list_item_clicked)
        self.revision_combo.currentIndexChanged.connect(self._revision_changed)
        self.controller.changed.connect(self._on_controller_changed)
        self.controller.message.connect(self._on_controller_message)

    # ---------------------------------------------------------------- messages
    def _on_controller_message(self, level: str, text: str) -> None:
        self._set_message(level, text)

    def _on_controller_changed(self) -> None:
        self.refresh(False)

    def _set_message(self, level: str, text: str) -> None:
        self._message_level = level or "info"
        self.message_label.setText(text or "")
        self.message_label.setObjectName({"error": "badgeErr", "warn": "badgeWarn",
                                          "ok": "badgeOk"}.get(level, "small"))
        try:
            self.message_label.style().unpolish(self.message_label)
            self.message_label.style().polish(self.message_label)
        except Exception:
            pass

    def message_text(self) -> str:
        return self.message_label.text()

    # ---------------------------------------------------------------- responsive / empty
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive()

    def _update_responsive(self) -> None:
        narrow = self.width() < NARROW_BREAKPOINT
        self._narrow = narrow
        self.back_btn.setVisible(bool(narrow and self._detail_open))
        if narrow:
            self.left_pane.setVisible(not self._detail_open)
            self.detail_pane.setVisible(bool(self._detail_open))
        else:
            self.left_pane.setVisible(True)
            self.detail_pane.setVisible(True)
            self.back_btn.setVisible(False)

    def is_narrow(self) -> bool:
        return self._narrow

    def _update_empty_state(self) -> None:
        try:
            all_devices = self.library.search_devices("", include_archived=True)
        except Exception:
            all_devices = []
        self.outer_stack.setCurrentWidget(self.empty_page if not all_devices else self.content_page)

    def back_to_list(self) -> None:
        self._remember_scroll()
        self._detail_open = False
        self._update_responsive()
        self._restore_scroll()
        self.list_widget.setFocus()

    def _remember_scroll(self) -> None:
        try:
            value = int(self.list_widget.verticalScrollBar().value())
        except Exception:
            value = 0
        self._last_scroll = value
        key = self._active_filter_key or self._filter_key()
        self._scroll_positions[key] = value

    def _restore_scroll(self) -> None:
        key = self._active_filter_key or self._filter_key()
        value = int(self._scroll_positions.get(key, 0))
        bar = self.list_widget.verticalScrollBar()
        bar.setValue(min(value, max(0, bar.maximum())))
        def _deferred(v=value):
            try:
                b = self.list_widget.verticalScrollBar()
                b.setValue(min(int(v), max(0, b.maximum())))
            except Exception:
                pass
        QTimer.singleShot(0, _deferred)

    # ---------------------------------------------------------------- filter / search
    def _filter_key(self) -> tuple:
        return (self.search_edit.text().strip().casefold(),
                self.filter_combo.currentData() or "all",
                bool(self.archived_check.isChecked()),
                int(getattr(self.library, "generation", 0)))

    def _filtered_devices(self) -> list[Device]:
        key = self._filter_key()
        if key in self._search_cache:
            self._search_cache_hits += 1
            ids = self._search_cache[key]
            out = []
            for did in ids:
                dev = self.library.get_device(did)
                if dev is not None:
                    out.append(dev)
            return out
        self._search_cache_misses += 1
        if len(self._search_cache) > 60:
            self._search_cache.clear()
        mode = self.filter_combo.currentData() or "all"
        query = self.search_edit.text().strip()
        try:
            devices = self.library.search_devices(
                query, include_archived=bool(self.archived_check.isChecked()),
                favorites_only=(mode == "favorites"), recent_only=(mode == "recent"))
        except Exception:
            devices = []
        self._search_cache[key] = [d.device_id for d in devices]
        return devices

    def search_cache_stats(self) -> dict:
        return {"hits": self._search_cache_hits, "misses": self._search_cache_misses,
                "size": len(self._search_cache)}

    def _search_changed(self, *_a) -> None:
        if self._filling:
            return
        self._active_filter_key = self._filter_key()
        self.refresh_list(keep_scroll=False)
        self._restore_scroll()

    def _filter_changed(self, *_a) -> None:
        if self._filling:
            return
        self._remember_scroll()
        mode = self.filter_combo.currentData() or "all"
        self._filter_mode = mode
        self._active_filter_key = self._filter_key()
        self._scroll_positions.setdefault(self._active_filter_key, 0)
        self.refresh_list(keep_scroll=False)
        self._restore_scroll()

    def set_filter(self, mode: str) -> None:
        idx = self.filter_combo.findData(mode)
        if idx >= 0:
            self.filter_combo.setCurrentIndex(idx)
            self._filter_changed()

    def set_show_archived(self, enabled: bool) -> None:
        self.archived_check.setChecked(bool(enabled))
        self._filter_changed()

    def search(self, text: str) -> None:
        self.search_edit.setText(str(text or ""))
        self._search_changed()

    # ---------------------------------------------------------------- list
    def _list_item_text(self, dev: Device) -> str:
        star = _tr("ui.sensor_lib.badge_favorite") if self.library.is_favorite(dev.device_id) else ""
        archived = (" " + _tr("ui.sensor_lib.badge_archived")) if dev.archived else ""
        sub = [dev.model or _tr("ui.sensor_lib.generic_curve"),
               _tr("ui.sensor_lib.revision_count", _0=str(len(dev.revisions)))]
        return star + dev.name + archived + "\n" + " · ".join(sub)

    def refresh_list(self, *, keep_scroll: bool = True) -> None:
        scroll_value = None
        if keep_scroll:
            try:
                scroll_value = int(self.list_widget.verticalScrollBar().value())
            except Exception:
                scroll_value = 0
        devices = self._filtered_devices()
        self._filling = True
        try:
            self.list_widget.blockSignals(True)
            self.list_widget.clear()
            current_row = -1
            for i, dev in enumerate(devices):
                item = QListWidgetItem(self._list_item_text(dev))
                item.setData(Qt.UserRole, dev.device_id)
                tip = [dev.name]
                if dev.model:
                    tip.append(_tr("ui.sensor_lib.field_model") + "：" + dev.model)
                if dev.serial:
                    tip.append(_tr("ui.sensor_lib.field_serial") + "：" + dev.serial)
                if dev.tags:
                    tip.append(_tr("ui.sensor_lib.field_tags") + "：" + ", ".join(dev.tags))
                item.setToolTip("\n".join(tip))
                self.list_widget.addItem(item)
                if dev.device_id == self._selected_device_id:
                    current_row = i
            if current_row < 0 and devices:
                current_row = 0
            if current_row >= 0:
                self.list_widget.setCurrentRow(current_row)
            self.list_widget.blockSignals(False)
            if current_row < 0:
                self._selected_device_id = None
                self._selected_revision_id = None
            else:
                dev = devices[current_row]
                if self._selected_device_id != dev.device_id:
                    self._selected_device_id = dev.device_id
                    self._selected_revision_id = None
        finally:
            self._filling = False
        self.list_count_label.setText(_tr("ui.sensor_lib.list_count", _0=str(len(devices))))
        self.list_empty_label.setVisible(len(devices) == 0)
        if scroll_value is not None:
            def _deferred(v=scroll_value):
                try:
                    b = self.list_widget.verticalScrollBar()
                    b.setValue(min(int(v), max(0, b.maximum())))
                except Exception:
                    pass
            try:
                bar = self.list_widget.verticalScrollBar()
                bar.setValue(min(int(scroll_value), max(0, bar.maximum())))
            except Exception:
                pass
            QTimer.singleShot(0, _deferred)

    def _list_selection_changed(self, current, previous) -> None:
        if self._filling:
            return
        self._remember_scroll()
        did = str(current.data(Qt.UserRole)) if current is not None else ""
        if not did:
            self._selected_device_id = None
            self._selected_revision_id = None
            self.refresh_detail()
            return
        if did != self._selected_device_id:
            self._selected_revision_id = None
        self._selected_device_id = did
        if self._narrow:
            self._detail_open = True
        self.refresh_detail()
        self._update_responsive()

    def _list_item_clicked(self, item) -> None:
        # ZH: 窄屏下点击已选中的条目也要进入详情（currentItemChanged 对同一行不会再次触发）。
        # EN: In narrow mode clicking the already-selected row must still open detail (currentItemChanged does not fire for the same row).
        if item is None or self._filling:
            return
        self._remember_scroll()
        did = str(item.data(Qt.UserRole))
        if not did:
            return
        if did != self._selected_device_id:
            self._selected_revision_id = None
        self._selected_device_id = did
        if self._narrow:
            self._detail_open = True
        self.refresh_detail()
        self._update_responsive()

    def select_device(self, device_id: str | None, revision_id: str | None = None, *,
                      open_detail: bool | None = None) -> None:
        "ZH: 只选择/预览器件，不应用、不绑定。 EN: Select/preview a device only; never applies or binds."
        self._selected_device_id = str(device_id) if device_id else None
        self._selected_revision_id = str(revision_id) if revision_id else None
        if open_detail is not None:
            self._detail_open = bool(open_detail)
        elif self._narrow and self._selected_device_id:
            self._detail_open = True
        devices = self._filtered_devices()
        if self._selected_device_id and not any(d.device_id == self._selected_device_id for d in devices):
            # ZH: 若当前筛选未包含目标，切回全部并清空搜索，确保可见。 EN: If the filter hides the target, switch to all/clear search so it becomes visible.
            self.search_edit.blockSignals(True); self.search_edit.setText(""); self.search_edit.blockSignals(False)
            idx = self.filter_combo.findData("all")
            self.filter_combo.blockSignals(True); self.filter_combo.setCurrentIndex(max(0, idx)); self.filter_combo.blockSignals(False)
            self.archived_check.blockSignals(True)
            if self.library.get_device(self._selected_device_id) is not None and self.library.get_device(self._selected_device_id).archived:
                self.archived_check.setChecked(True)
            self.archived_check.blockSignals(False)
            self._active_filter_key = self._filter_key()
        self.refresh_list()
        self.refresh_detail()
        self._update_responsive()

    # ---------------------------------------------------------------- detail
    def current_device(self) -> Device | None:
        if not self._selected_device_id:
            return None
        return self.library.get_device(self._selected_device_id)

    def current_revision(self, device: Device | None = None) -> Revision | None:
        dev = device or self.current_device()
        if dev is None:
            return None
        if self._selected_revision_id:
            rev = dev.revision(self._selected_revision_id)
            if rev is not None:
                return rev
        return dev.default_revision()

    def _device_info_text(self, dev: Device) -> str:
        def row(caption, value):
            return caption + "：" + (value if value not in (None, "") else "—")
        lines = [
            row(_tr("ui.sensor_lib.field_model"), dev.model),
            row(_tr("ui.sensor_lib.field_vendor"), dev.vendor),
            row(_tr("ui.sensor_lib.field_batch"), dev.batch),
            row(_tr("ui.sensor_lib.field_serial"), dev.serial),
            row(_tr("ui.sensor_lib.field_array"), array_text(dev.array_rows, dev.array_cols) or _tr("ui.sensor_lib.generic_curve")),
            row(_tr("ui.sensor_lib.field_tags"), ", ".join(dev.tags)),
            row(_tr("ui.sensor_lib.field_created"), _display_time(dev.created_utc)),
            row(_tr("ui.sensor_lib.field_updated"), _display_time(dev.updated_utc)),
        ]
        if dev.archived:
            lines.append(row(_tr("ui.sensor_lib.archive"), _tr("ui.sensor_lib.badge_archived") + " " + _display_time(dev.archived_utc)))
        return "\n".join(lines)

    def _revision_info_text(self, dev: Device, rev: Revision) -> str:
        rlo, rhi = rev.resistance_range()
        plo, phi = rev.pressure_range()
        cov = rev.coverage((0.0, 1000.0))
        covered = cov["covered_pressure_kpa"]
        uncovered = cov["uncovered_pressure_kpa"]
        cov_text = _tr("ui.sensor_lib.coverage_value", _0=plo, _1=phi,
                       _2=("[" + _fmt_num(covered[0], 1) + "–" + _fmt_num(covered[1], 1) + "]" if covered else _tr("ui.sensor_lib.coverage_none")),
                       _3=(", ".join("[" + _fmt_num(a, 1) + "–" + _fmt_num(b, 1) + "]" for a, b in uncovered) if uncovered else _tr("ui.sensor_lib.coverage_uncovered_none")))
        lines = [
            _tr("ui.sensor_lib.field_points") + "：" + str(rev.n_points),
            _tr("ui.sensor_lib.field_direction") + "：" + sl.direction_label(rev.direction_code, rev.direction_raw),
            _tr("ui.sensor_lib.field_method") + "：" + _method_label(rev.method),
            _tr("ui.sensor_lib.field_source") + "：" + (rev.source_name or "—"),
            _tr("ui.sensor_lib.field_calibration_id") + "：" + (rev.calibration_id or "—"),
            _tr("ui.sensor_lib.field_date") + "：" + (rev.source_date or "—"),
            _tr("ui.sensor_lib.field_units") + "：" + _tr("ui.sensor_lib.field_units_value", _0=rev.input_unit_r, _1=rev.input_unit_p),
            _tr("ui.sensor_lib.field_range_r") + "：" + _format_range(rlo, rhi, "Ω"),
            _tr("ui.sensor_lib.field_range_p") + "：" + _format_range(plo, phi, "kPa"),
            _tr("ui.sensor_lib.field_coverage") + "：" + cov_text,
            _tr("ui.sensor_lib.field_digest") + "：" + (rev.data_digest[:23] + "…" if rev.data_digest else "—"),
            _tr("ui.sensor_lib.field_notes") + "：" + (rev.notes or "—"),
        ]
        return "\n".join(lines)

    def refresh_detail(self) -> None:
        dev = self.current_device()
        if dev is None:
            self.detail_body.setVisible(False)
            self.detail_scroll.setVisible(False)
            self.detail_placeholder.setVisible(True)
            self._render_targets(None)
            return
        self.detail_placeholder.setVisible(False)
        self.detail_body.setVisible(True)
        self.detail_scroll.setVisible(True)
        self.detail_title.setText(dev.name)
        badges = []
        if dev.archived:
            badges.append(_tr("ui.sensor_lib.badge_archived"))
        fav = self.library.is_favorite(dev.device_id)
        if fav:
            badges.append(_tr("ui.sensor_lib.badge_favorite").strip())
        badges.append(_tr("ui.sensor_lib.revision_count", _0=str(len(dev.revisions))))
        self.detail_badges.setText(" · ".join(badges))
        self.favorite_btn.setText(_tr("ui.sensor_lib.favorite_remove") if fav else _tr("ui.sensor_lib.favorite_add"))
        self.detail_info.setText(self._device_info_text(dev))
        self.rename_btn.setEnabled(not dev.archived)
        self.duplicate_btn.setEnabled(True)
        self.archive_btn.setText(_tr("ui.sensor_lib.unarchive") if dev.archived else _tr("ui.sensor_lib.archive"))
        self.new_revision_btn.setEnabled(not dev.archived)
        self.export_btn.setEnabled(True)
        self.export_csv_btn.setEnabled(True)
        self.delete_btn.setEnabled(True)
        # revisions
        rev = self.current_revision(dev)
        self.revision_combo.blockSignals(True)
        self.revision_combo.clear()
        for item in dev.revisions:
            tags = []
            if item.revision_id == dev.default_revision_id:
                tags.append(_tr("ui.sensor_lib.badge_default"))
            tags.append(_method_label(item.method))
            label = item.display_version + ("（" + " · ".join(tags) + "）" if tags else "")
            self.revision_combo.addItem(label, item.revision_id)
        if rev is not None:
            idx = self.revision_combo.findData(rev.revision_id)
            if idx >= 0:
                self.revision_combo.setCurrentIndex(idx)
            else:
                rev = dev.default_revision()
        self.revision_combo.blockSignals(False)
        if rev is None:
            self.revision_info.setText(_tr("ui.sensor_lib.revision_missing"))
            self.chart.set_data([])
            self.points_table.setRowCount(0)
            self._render_targets(dev)
            return
        self._selected_revision_id = rev.revision_id
        self.set_default_btn.setEnabled(not dev.archived and rev.revision_id != dev.default_revision_id)
        self.revision_info.setText(self._revision_info_text(dev, rev))
        _populate_points_table(self.points_table, rev.points, limit=self._preview_rows_limit)
        self.chart.set_data(rev.points, method=rev.method, device=dev, revision=rev,
                            log_x=self.log_check.isChecked())
        self.estimate_note.setText(_tr("ui.sensor_lib.estimate_note", _0=_method_label(rev.method)))
        self._update_estimate()
        self._render_targets(dev)

    def _render_targets(self, dev: Device | None) -> None:
        targets = self.controller.targets()
        self._target_tokens = {t.key: t.token for t in targets}
        self._target_labels = {t.key: t.display_label() for t in targets}
        current = self.target_combo.currentData() if self.target_combo.count() else None
        active = None
        try:
            active = self.controller.host.active_board_key()
        except Exception:
            active = None
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for target in targets:
            text = target.display_label()
            if not target.connected:
                text = text + "（" + _tr("ui.sensor_lib.target_disconnected") + "）"
            elif target.locked_reason:
                text = text + "（" + _tr("ui.sensor_lib.target_locked_short") + "）"
            self.target_combo.addItem(text, target.key)
        if not targets:
            self.target_combo.addItem(_tr("ui.sensor_lib.apply_no_target"), None)
        existing = {t.key: t for t in targets}
        def _editable(key):
            t = existing.get(key)
            return bool(t is not None and t.connected and not t.locked_reason)
        idx = -1
        if current is not None and _editable(current):
            idx = self.target_combo.findData(current)
        if idx < 0 and active is not None and _editable(active):
            idx = self.target_combo.findData(active)
        if idx < 0:
            # ZH: 优先空闲/可编辑的板卡，避免锁定板卡挡住其他空闲板；没有空闲板时保留原选择或第一块。
            # EN: Prefer an idle/editable board so a locked board never hides other idle boards; with none, keep the previous choice or the first board.
            for i, target in enumerate(targets):
                if target.connected and not target.locked_reason:
                    idx = i
                    break
        if idx < 0 and current is not None:
            idx = self.target_combo.findData(current)
        if idx < 0 and active is not None:
            idx = self.target_combo.findData(active)
        if idx < 0 and targets:
            idx = 0
        if idx >= 0:
            self.target_combo.setCurrentIndex(idx)
        self.target_combo.blockSignals(False)
        self._update_apply_enabled(dev)

    def _apply_target_changed(self, *_a) -> None:
        self._update_apply_enabled(self.current_device())

    def _selected_target(self) -> BoardTarget | None:
        key = self.target_combo.currentData() if self.target_combo.count() else None
        if not key:
            return None
        return self.controller.target(str(key))

    def _update_apply_enabled(self, dev: Device | None = None) -> None:
        target = self._selected_target()
        reason = ""
        if dev is None:
            reason = _tr("ui.sensor_lib.no_selection")
        elif target is None:
            reason = _tr("ui.sensor_lib.apply_no_target")
        elif not target.connected:
            reason = _tr("ui.sensor_lib.apply_target_missing")
        elif target.locked_reason:
            reason = _tr("ui.sensor_lib.locked", _0=target.locked_reason)
        self.apply_btn.setEnabled(bool(dev is not None and target is not None and not reason))
        self.lock_hint.setText(reason)
        self.lock_hint.setVisible(bool(reason))

    def _revision_changed(self, *_a) -> None:
        if self._filling:
            return
        rid = self.revision_combo.currentData()
        dev = self.current_device()
        if dev is None or not rid:
            return
        self._selected_revision_id = str(rid)
        self.refresh_detail()
        # ZH: 切换版本只预览，不应用到任何板卡。 EN: Changing the version only previews; never applies to any board.

    def _log_toggled(self, checked: bool) -> None:
        self.chart.set_log_x(bool(checked))
        # ZH: 只切换绘制方式；预估与实时换算算法不变。 EN: Only switches the drawing mode; estimate and live conversion algorithms are unchanged.
        self._update_estimate()

    def set_log_display(self, enabled: bool) -> None:
        self.log_check.setChecked(bool(enabled))

    def estimate(self, resistance_ohm) -> tuple[float | None, str]:
        dev = self.current_device()
        rev = self.current_revision(dev)
        if dev is None or rev is None:
            return None, _tr("ui.sensor_lib.no_selection")
        try:
            r = float(resistance_ohm)
        except Exception:
            return None, _tr("ui.sensor_lib.estimate_invalid")
        if not math.isfinite(r) or r <= 0:
            return None, _tr("ui.sensor_lib.estimate_invalid")
        return sl.estimate_pressure(dev, rev, r, method=rev.method)

    def _estimate_changed(self, *_a) -> None:
        self._update_estimate()

    def _update_estimate(self) -> None:
        dev = self.current_device()
        rev = self.current_revision(dev)
        if dev is None or rev is None:
            self.estimate_result.setText("")
            self._last_estimate = None
            return
        value = float(self.estimate_spin.value())
        v, reason = self.estimate(value)
        self._last_estimate = {"resistance_ohm": value, "value": v, "reason": reason}
        if v is not None:
            self.estimate_result.setText(_tr("ui.sensor_lib.estimate_result", _0=float(v)))
            self.estimate_result.setProperty("estimate_ok", True)
        else:
            lo, hi = rev.pressure_range()
            if "超出" in reason or "coverage" in reason.lower() or "超出曲线" in reason:
                text = _tr("ui.sensor_lib.estimate_out", _0=reason, _1=float(lo), _2=float(hi))
            else:
                text = reason or _tr("ui.sensor_lib.estimate_invalid")
            self.estimate_result.setText(text)
            self.estimate_result.setProperty("estimate_ok", False)
        try:
            self.estimate_result.style().unpolish(self.estimate_result)
            self.estimate_result.style().polish(self.estimate_result)
        except Exception:
            pass

    # ---------------------------------------------------------------- actions
    def _import_curve_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, _tr("ui.sensor_lib.import_title"), str(Path.home()),
                                              _tr("ui.sensor_lib.import_curve_filter"))
        if path:
            self.import_curve(path, modal=True)

    def _import_device_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, _tr("ui.sensor_lib.json_import_title"), str(Path.home()),
                                              _tr("ui.sensor_lib.import_device_filter"))
        if path:
            self.import_device_json(path, modal=True)

    def import_curve_dialog(self, path) -> ImportCurveDialog:
        "ZH: 构造曲线导入预览对话框（不自动 exec，便于测试与集成）。 EN: Build the curve import preview dialog without exec (for tests/integration)."
        return ImportCurveDialog(self.controller, path, self)

    def import_curve(self, path=None, *, modal: bool = False) -> ImportCurveDialog | None:
        if path is None:
            self._import_curve_clicked()
            return None
        dlg = self.import_curve_dialog(path)
        dlg.finished.connect(lambda _r=0, d=dlg: self._after_import_dialog(d))
        if modal:
            dlg.exec()
        return dlg

    def import_device_dialog(self, path) -> ImportDeviceDialog:
        return ImportDeviceDialog(self.controller, path, self)

    def import_device_json(self, path=None, *, modal: bool = False, action: str | None = None,
                           name: str | None = None, notify: bool = True) -> ImportDeviceDialog | None:
        if path is None:
            self._import_device_clicked()
            return None
        dlg = self.import_device_dialog(path)
        if action is not None:
            dlg.act(action, name=name, notify=notify)
            self._after_import_dialog(dlg)
            return dlg
        dlg.finished.connect(lambda _r=0, d=dlg: self._after_import_dialog(d))
        if modal:
            dlg.exec()
        return dlg

    def _after_import_dialog(self, dlg) -> None:
        dev = None
        if isinstance(dlg, ImportCurveDialog) and dlg.save_result is not None and dlg.save_result.device is not None:
            dev = dlg.save_result.device
        elif isinstance(dlg, ImportDeviceDialog) and dlg.outcome is not None and dlg.outcome.device is not None:
            dev = dlg.outcome.device
        self.refresh(False)
        if dev is not None:
            self.select_device(dev.device_id)
            self._set_message("ok", _tr("ui.sensor_lib.select_after_save", _0=dev.name))

    def show_example(self) -> ExampleDialog:
        dlg = ExampleDialog(self)
        dlg.exec()
        return dlg

    def example_dialog(self) -> ExampleDialog:
        return ExampleDialog(self)

    def _new_revision_clicked(self) -> None:
        dev = self.current_device()
        rev = self.current_revision(dev)
        if dev is None or rev is None:
            return
        dlg = NewRevisionDialog(self, dev, rev, self)
        dlg.exec()
        if dlg.commit_result is not None and dlg.commit_result.get("device") is not None:
            updated = dlg.commit_result["device"]
            new_rev = dlg.commit_result.get("revision")
            self.refresh(False)
            self.select_device(updated.device_id, new_rev.revision_id if new_rev else None)

    def new_revision_dialog(self) -> NewRevisionDialog | None:
        dev = self.current_device()
        rev = self.current_revision(dev)
        if dev is None or rev is None:
            return None
        return NewRevisionDialog(self, dev, rev, self)

    def commit_new_revision(self, *, display_version: str | None = None, method: str | None = None,
                            points=None, notes: str | None = None, set_default: bool = False,
                            base_revision_id: str | None = None) -> dict:
        "ZH: 由当前/指定修订创建新修订（新 ID；默认方法与点可改；旧版本保留；不自动应用）。 EN: Create a new revision from the current/given one (new id; method/points editable; old versions kept; never auto-applied)."
        dev = self.current_device()
        if dev is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.no_selection")}
        base = dev.revision(base_revision_id) if base_revision_id else self.current_revision(dev)
        if base is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.revision_missing")}
        pts = list(points) if points is not None else list(base.points)
        try:
            rev = sl.make_revision(
                pts, method=(method or base.method), direction=base.direction_code,
                direction_raw=base.direction_raw, input_unit_r=base.input_unit_r,
                input_unit_p=base.input_unit_p, calibration_id=base.calibration_id,
                source_name=base.source_name, source_date=base.source_date,
                notes=(base.notes if notes is None else notes), label=base.label,
                display_version=(display_version or ""))
        except Exception as exc:
            message = _tr("ui.sensor_lib.new_revision_failed", _0=str(exc))
            self._set_message("error", message)
            return {"ok": False, "message": message}
        res = self.controller.add_revision(dev.device_id, rev, display_version=display_version,
                                           set_default=bool(set_default), etag=dev.etag, notify=False)
        if res.get("ok"):
            updated = res["device"]; new_rev = res["revision"]
            self.refresh(False)
            self.select_device(updated.device_id, new_rev.revision_id if new_rev else None)
            self._set_message("ok", res.get("message", ""))
        else:
            self._set_message("error", res.get("message", ""))
        return res

    def rename_selected(self, new_name: str | None = None) -> dict:
        dev = self.current_device()
        if dev is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.no_selection")}
        if new_name is None:
            new_name, ok = QInputDialog.getText(self, _tr("ui.sensor_lib.rename_title"),
                                                _tr("ui.sensor_lib.rename_hint"), text=dev.name)
            if not ok:
                return {"ok": False, "status": "cancelled", "message": ""}
        res = self.controller.rename(dev.device_id, str(new_name), etag=dev.etag, notify=True)
        self.refresh(False)
        if res.get("device") is not None:
            self.select_device(res["device"].device_id)
        return res

    def duplicate_selected(self, new_name: str | None = None) -> dict:
        dev = self.current_device()
        if dev is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.no_selection")}
        if new_name is None:
            default = _tr("ui.sensor_lib.duplicate_default", _0=dev.name)
            new_name, ok = QInputDialog.getText(self, _tr("ui.sensor_lib.duplicate_title"),
                                                _tr("ui.sensor_lib.rename_hint"), text=default)
            if not ok:
                return {"ok": False, "status": "cancelled", "message": ""}
        res = self.controller.duplicate(dev.device_id, str(new_name), etag=dev.etag, notify=True)
        self.refresh(False)
        if res.get("device") is not None:
            self.select_device(res["device"].device_id)
        return res

    def archive_selected(self, *, confirm: bool = True) -> dict:
        dev = self.current_device()
        if dev is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.no_selection")}
        was_archived = bool(dev.archived)
        res = self.controller.archive(dev.device_id, unarchive=was_archived, confirm=confirm,
                                      etag=dev.etag, notify=True)
        if not was_archived and res.get("ok"):
            # ZH: 归档后默认列表不再显示该器件；清空选中并返回列表，不自动打开“显示归档”。
            # EN: An archived device leaves the default list; clear the selection and return to the list without auto-enabling Show archived.
            self._selected_device_id = None
            self._selected_revision_id = None
            self._detail_open = False
        self.refresh(False)
        if was_archived and res.get("device") is not None:
            self.select_device(dev.device_id)
        return res

    def unarchive_selected(self, *, confirm: bool = False) -> dict:
        dev = self.current_device()
        if dev is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.no_selection")}
        res = self.controller.archive(dev.device_id, unarchive=True, confirm=confirm, etag=dev.etag, notify=True)
        self.refresh(False)
        if res.get("device") is not None:
            self.select_device(dev.device_id)
        return res

    def delete_selected(self, *, confirm: bool = True) -> dict:
        dev = self.current_device()
        if dev is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.no_selection")}
        res = self.controller.delete_device(dev.device_id, confirm=confirm, notify=True)
        self.refresh(False)
        if res.get("ok"):
            self._selected_device_id = None
            self._selected_revision_id = None
            self._detail_open = False
            self.refresh(False)
        return res

    def toggle_favorite(self) -> bool:
        dev = self.current_device()
        if dev is None:
            return False
        flag = self.library.set_favorite(dev.device_id, not self.library.is_favorite(dev.device_id))
        self._set_message("ok", _tr("ui.sensor_lib.favorite_added") if flag else _tr("ui.sensor_lib.favorite_removed"))
        self.refresh(False)
        return flag

    def set_default_selected(self) -> dict:
        dev = self.current_device()
        rev = self.current_revision(dev)
        if dev is None or rev is None:
            return {"ok": False, "message": _tr("ui.sensor_lib.no_selection")}
        res = self.controller.set_default(dev.device_id, rev.revision_id, etag=dev.etag, notify=True)
        self.refresh(False)
        if res.get("device") is not None:
            self.select_device(dev.device_id, rev.revision_id)
        return res

    def export_selected(self, path=None) -> Path | None:
        dev = self.current_device()
        if dev is None:
            self._set_message("error", _tr("ui.sensor_lib.export_no_device"))
            return None
        if path is None:
            default_path = str(Path.home() / sl.suggest_export_filename(dev))
            path, _ = QFileDialog.getSaveFileName(self, _tr("ui.sensor_lib.export_title"),
                                                  default_path, _tr("ui.sensor_lib.export_filter"))
            if not path:
                return None
        try:
            out = self.library.export_device(dev.device_id, path)
        except Exception as exc:
            message = _tr("ui.sensor_lib.export_failed", _0=str(exc))
            self._set_message("error", message)
            self.controller._report("error", message)
            return None
        message = _tr("ui.sensor_lib.export_ok", _0=str(out))
        self._set_message("ok", message)
        self.controller._report("ok", message)
        return out

    def export_csv_selected(self, path=None) -> Path | None:
        dev = self.current_device()
        rev = self.current_revision(dev)
        if dev is None or rev is None:
            self._set_message("error", _tr("ui.sensor_lib.export_no_device"))
            return None
        if path is None:
            default_path = str(Path.home() / (sl.suggest_export_filename(dev).replace(".sensor.json", ".csv")))
            path, _ = QFileDialog.getSaveFileName(self, _tr("ui.sensor_lib.export_csv_title"),
                                                  default_path, "CSV (*.csv)")
            if not path:
                return None
        try:
            out = self.library.export_curve_csv(dev.device_id, rev.revision_id, path)
        except Exception as exc:
            message = _tr("ui.sensor_lib.export_failed", _0=str(exc))
            self._set_message("error", message)
            self.controller._report("error", message)
            return None
        message = _tr("ui.sensor_lib.export_ok", _0=str(out))
        self._set_message("ok", message)
        self.controller._report("ok", message)
        return out

    def apply_selected(self, board_key: str | None = None, *, confirm: bool = True,
                       method: str | None = None) -> ApplyResult:
        dev = self.current_device()
        rev = self.current_revision(dev)
        if dev is None or rev is None:
            message = _tr("ui.sensor_lib.no_selection")
            self._set_message("error", message)
            return ApplyResult(ok=False, message=message)
        if board_key is None:
            board_key = self.target_combo.currentData() if self.target_combo.count() else None
        if not board_key:
            message = _tr("ui.sensor_lib.apply_no_target")
            self._set_message("error", message)
            return ApplyResult(ok=False, message=message)
        token = self._target_tokens.get(str(board_key))
        res = self.controller.apply(dev.device_id, rev.revision_id, str(board_key),
                                    method=method or rev.method, target_token=token,
                                    confirm=confirm, notify=True)
        self._set_message("ok" if res.ok else ("info" if res.message == _tr("ui.sensor_lib.apply_cancelled") else "error"),
                          res.message)
        self.refresh(False)
        return res

    def reload_library(self) -> dict:
        res = self.controller.reload_library()
        self.refresh(False)
        if res.get("message"):
            self._set_message("warn" if res.get("problems") else "ok", res["message"])
        if res.get("ok"):
            self._update_empty_state()
        return res

    def refresh(self, reload: bool = False) -> None:
        if reload:
            try:
                self.library.reload()
            except Exception:
                pass
        self._update_empty_state()
        self.refresh_list()
        self.refresh_detail()
        self._update_responsive()

    # ---------------------------------------------------------------- retranslate
    def retranslate_ui(self) -> None:
        self.title_label.setText(_tr("ui.sensor_lib.title"))
        self.refresh_btn.setText(_tr("ui.sensor_lib.refresh"))
        self.import_curve_btn.setText(_tr("ui.sensor_lib.import_curve"))
        self.import_device_btn.setText(_tr("ui.sensor_lib.import_device"))
        self.empty_title.setText(_tr("ui.sensor_lib.empty_title"))
        self.empty_hint.setText(_tr("ui.sensor_lib.empty_hint"))
        self.empty_import_btn.setText(_tr("ui.sensor_lib.import_curve"))
        self.empty_device_btn.setText(_tr("ui.sensor_lib.import_device"))
        self.example_btn.setText(_tr("ui.sensor_lib.view_example"))
        self.empty_note.setText(_tr("ui.sensor_lib.empty_example_note"))
        self.search_edit.setPlaceholderText(_tr("ui.sensor_lib.search_placeholder"))
        self.archived_check.setText(_tr("ui.sensor_lib.show_archived"))
        self.list_empty_label.setText(_tr("ui.sensor_lib.list_empty"))
        self.back_btn.setText(_tr("ui.sensor_lib.back"))
        self.detail_placeholder.setText(_tr("ui.sensor_lib.detail_no_selection"))
        self.favorite_btn.setText(_tr("ui.sensor_lib.favorite_add"))
        self.rename_btn.setText(_tr("ui.sensor_lib.rename"))
        self.duplicate_btn.setText(_tr("ui.sensor_lib.duplicate"))
        self.archive_btn.setText(_tr("ui.sensor_lib.archive"))
        self.delete_btn.setText(_tr("ui.sensor_lib.delete"))
        self.set_default_btn.setText(_tr("ui.sensor_lib.set_default"))
        self.new_revision_btn.setText(_tr("ui.sensor_lib.new_revision"))
        self.export_btn.setText(_tr("ui.sensor_lib.export"))
        self.export_csv_btn.setText(_tr("ui.sensor_lib.export_csv"))
        self.chart_title.setText(_tr("ui.sensor_lib.chart_title"))
        self.log_check.setText(_tr("ui.sensor_lib.chart_log_x"))
        self.revision_label.setText(_tr("ui.sensor_lib.revision_label"))
        self.estimate_title.setText(_tr("ui.sensor_lib.estimate_title"))
        self.estimate_input_label.setText(_tr("ui.sensor_lib.estimate_input"))
        self.estimate_btn.setText(_tr("ui.sensor_lib.estimate_button"))
        self.apply_target_label.setText(_tr("ui.sensor_lib.apply_target"))
        self.apply_btn.setText(_tr("ui.sensor_lib.apply_to_board"))
        mode = self.filter_combo.currentData() or "all"
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        for label, m in ((_tr("ui.sensor_lib.filter_all"), "all"),
                         (_tr("ui.sensor_lib.filter_recent"), "recent"),
                         (_tr("ui.sensor_lib.filter_favorites"), "favorites")):
            self.filter_combo.addItem(label, m)
        idx = self.filter_combo.findData(mode)
        self.filter_combo.setCurrentIndex(max(0, idx))
        self.filter_combo.blockSignals(False)
        self._search_cache.clear()
        self.refresh(False)


# --------------------------------------------------------------------------- panel | ZH: 组合面板
class SensorLibraryPanel(QWidget):
    "ZH: 当前绑定卡片 + 传感器库管理页的组合，便于嵌入现有“标定”页；宿主通过 LibraryHost 接线。 EN: Current-binding card + library page for embedding into the existing Calibration page; wire the host through LibraryHost."

    def __init__(self, library: SensorLibrary, host: LibraryHost | None = None, parent=None):
        super().__init__(parent)
        self.library = library
        self.controller = LibraryController(library, host, self)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        self.binding_card = CurrentBindingCard(self.controller, self)
        self.library_view = SensorLibraryView(self.controller, self)
        root.addWidget(self.binding_card)
        root.addWidget(self.library_view, 1)
        self.binding_card.browseRequested.connect(self._focus_library)
        self.card = self.binding_card
        self.view = self.library_view

    def _focus_library(self) -> None:
        self.library_view.search_edit.setFocus()
        self.library_view.list_widget.setFocus()

    def refresh(self, reload: bool = False) -> None:
        self.binding_card.refresh()
        self.library_view.refresh(reload)

    def retranslate_ui(self) -> None:
        self.binding_card.retranslate_ui()
        self.library_view.retranslate_ui()


__all__ = [
    "BoardTarget", "LibraryHost", "LibraryController", "ApplyResult", "SaveResult",
    "CurveChart", "ImportCurveDialog", "ImportDeviceDialog", "NewRevisionDialog",
    "SaveBindingDialog", "ExampleDialog", "CurrentBindingCard", "SensorLibraryView",
    "SensorLibraryPanel", "parse_array_text", "parse_points_text", "points_to_text",
    "EXAMPLE_POINTS", "NARROW_BREAKPOINT",
]
