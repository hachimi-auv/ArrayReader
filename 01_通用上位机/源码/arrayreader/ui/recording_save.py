"""ZH: 记录保存面板与历史导入对话框：结束录制后由用户明确选择保存位置/名称、稍后处理或放弃；草稿绝不自动成为正式记录。
EN: Recording save panel and history import dialog: after recording ends the user explicitly chooses a save location/name, handles it later or discards it; a draft never becomes a formal recording automatically.
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from .. import recording_store as RS
from ..i18n import tr as _tr
from .update_dialogs import format_bytes


def _format_duration(seconds) -> str:
    try:
        s = max(0.0, float(seconds or 0.0))
    except Exception:
        s = 0.0
    return f"{s:.2f} s"


class SaveRecordingPanel(QDialog):
    """ZH: 轻量、非模态的“保存本次录制？”面板；关闭/Esc 等同稍后处理，放弃需二次确认。 EN: Lightweight non-modal Save this recording panel; close/Esc equals Later, Discard needs a second confirmation."""

    def __init__(self, win, store, draft_id: str, parent=None):
        super().__init__(win if parent is None else parent)
        self.win = win
        self.store = store
        self.draft_id = str(draft_id or "")
        self.result = None
        self._saved = False
        self._index_pending = False
        self._discard_armed = False
        self._empty = False
        self._closed_done = False
        self._saving = False
        self._save_thread = None
        self._save_poll = None
        self._save_holder = {}
        self.setWindowTitle(_tr("ui.rec.save.title"))
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(7)
        self.title = QLabel(_tr("ui.rec.save.title"))
        self.title.setObjectName("heading")
        lay.addWidget(self.title)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.info)
        self.warn = QLabel("")
        self.warn.setWordWrap(True)
        self.warn.setObjectName("small")
        lay.addWidget(self.warn)
        prow = QHBoxLayout()
        prow.addWidget(QLabel(_tr("ui.rec.save.parent")))
        self.parent_edit = QLineEdit()
        self.parent_edit.setAccessibleName(_tr("ui.rec.save.parent"))
        prow.addWidget(self.parent_edit, 1)
        self.browse_btn = QPushButton(_tr("ui.rec.save.browse"))
        self.browse_btn.clicked.connect(self._browse)
        prow.addWidget(self.browse_btn)
        lay.addLayout(prow)
        nrow = QHBoxLayout()
        nrow.addWidget(QLabel(_tr("ui.rec.save.name")))
        self.name_edit = QLineEdit()
        self.name_edit.setAccessibleName(_tr("ui.rec.save.name"))
        nrow.addWidget(self.name_edit, 1)
        lay.addLayout(nrow)
        self.final_label = QLabel("")
        self.final_label.setWordWrap(True)
        self.final_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.final_label)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.status)
        self.incomplete_check = QCheckBox(_tr("ui.rec.save.incomplete_ack"))
        self.incomplete_check.setVisible(False)
        lay.addWidget(self.incomplete_check)
        lay.addStretch(1)
        row = QHBoxLayout()
        self.save_btn = QPushButton(_tr("ui.rec.save.save"))
        self.save_btn.setObjectName("primary")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        self.retry_btn = QPushButton(_tr("ui.rec.save.retry_index"))
        self.retry_btn.setVisible(False)
        self.retry_btn.clicked.connect(self._retry_index)
        row.addWidget(self.retry_btn)
        row.addStretch(1)
        self.later_btn = QPushButton(_tr("ui.rec.save.later"))
        self.later_btn.setAutoDefault(False)
        self.later_btn.clicked.connect(self._later)
        row.addWidget(self.later_btn)
        self.discard_btn = QPushButton(_tr("ui.rec.save.discard"))
        self.discard_btn.setAutoDefault(False)
        self.discard_btn.setDefault(False)
        self.discard_btn.clicked.connect(self._discard)
        row.addWidget(self.discard_btn)
        lay.addLayout(row)
        self.parent_edit.textChanged.connect(self._validate)
        self.name_edit.textChanged.connect(self._validate)
        self.incomplete_check.toggled.connect(lambda _c: self._validate())
        self._load()

    def _load(self):
        try:
            d = self.store.load_draft(self.draft_id)
        except Exception as exc:
            self.info.setText(str(exc))
            self.save_btn.setEnabled(False)
            return
        self.draft = d
        source = _tr("ui.rec.save.source_sim") if d.source == "sim" else _tr("ui.rec.save.source_real")
        board = (d.board or {})
        board_name = str(board.get("alias") or board.get("label") or board.get("name") or (d.label or "")) or "—"
        uid = str(board.get("uid_hex") or board.get("uid") or "")[-4:]
        if uid:
            board_name = f"{board_name} #{uid}"
        complete = bool((d.verification or {}).get("ok", False)) and not d.incomplete and d.state == RS.STATE_READY
        integrity = _tr("ui.rec.save.integrity_ok") if complete else _tr("ui.rec.save.integrity_warn")
        self.info.setText(_tr("ui.rec.save.info", _0=source, _1=board_name, _2=d.started_utc or d.created_utc or "—",
                               _3=_format_duration(d.duration_s), _4=d.frames, _5=format_bytes(d.data_bytes), _6=integrity))
        self.info.setAccessibleName(self.info.text())
        self._empty = bool(d.state == RS.STATE_EMPTY or (d.frames <= 0 and d.state == RS.STATE_EMPTY))
        interrupted = bool(d.state == RS.STATE_INTERRUPTED or d.incomplete)
        if self._empty:
            self.warn.setText(_tr("ui.rec.save.empty"))
        elif interrupted:
            self.warn.setText(_tr("ui.rec.save.integrity_warn") + " — " + _tr("ui.rec.save.incomplete_ack"))
            self.incomplete_check.setVisible(True)
        settings = getattr(self.win, "settings", None)
        remember = bool(settings is not None and str(settings.value("record/remember_parent", "0")).lower() in ("1", "true", "yes"))
        parent = ""
        if remember and settings is not None:
            parent = str(settings.value("record/save_parent", "") or "")
        if not parent:
            try:
                from PySide6.QtCore import QStandardPaths
                parent = str(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or (Path.home() / "Documents"))
            except Exception:
                parent = str(Path.home() / "Documents")
        self.parent_edit.setText(parent)
        self.name_edit.setText(str(d.suggested_name or d.name_hint or RS.suggest_recording_name(board, d.session, rows=d.rows, cols=d.cols)))
        self._validate()

    def _browse(self):
        start = self.parent_edit.text().strip() or str(Path.home())
        p = QFileDialog.getExistingDirectory(self, _tr("ui.rec.save.choose_parent_title"), start)
        if p:
            self.parent_edit.setText(p)
            self._validate()

    def _validate(self):
        parent = self.parent_edit.text().strip()
        name = self.name_edit.text().strip()
        if self._saved:
            return
        if self._empty:
            self.final_label.setText("")
            self.status.setText(_tr("ui.rec.save.empty"))
            self.save_btn.setEnabled(False)
            return
        try:
            v = self.store.validate_target(parent, name)
        except Exception as exc:
            self.final_label.setText("")
            self.status.setText(_tr("ui.rec.save.failed", _0=str(exc)))
            self.save_btn.setEnabled(False)
            return
        if v.target:
            self.final_label.setText(_tr("ui.rec.save.final_path", _0=v.target))
        else:
            self.final_label.setText("")
        if v.ok:
            if self.incomplete_check.isVisible() and not self.incomplete_check.isChecked():
                self.status.setText(_tr("ui.rec.save.integrity_warn") + " — " + _tr("ui.rec.save.incomplete_ack"))
                self.save_btn.setEnabled(False)
            else:
                self.status.setText(_tr("ui.rec.save.path_ok"))
                self.save_btn.setEnabled(True)
        else:
            msg = v.message or v.code or ""
            if v.code in ("name_conflict", "exists", "target_exists"):
                msg = _tr("ui.rec.save.name_conflict", _0=v.target or name)
                if v.suggested_name:
                    msg += " · " + _tr("ui.rec.save.suggest", _0=v.suggested_name)
            self.status.setText(_tr("ui.rec.save.path_invalid", _0=msg))
            self.save_btn.setEnabled(False)

    def _set_saving_ui(self, saving: bool) -> None:
        self._saving = bool(saving)
        if saving:
            self.save_btn.setEnabled(False)
            self.later_btn.setEnabled(False)
            self.discard_btn.setEnabled(False)
            self.browse_btn.setEnabled(False)
            self.retry_btn.setEnabled(False)
            self.parent_edit.setEnabled(False)
            self.name_edit.setEnabled(False)
        else:
            self.later_btn.setEnabled(True)
            self.discard_btn.setEnabled(True)
            self.browse_btn.setEnabled(True)
            self.retry_btn.setEnabled(True)
            self.parent_edit.setEnabled(True)
            self.name_edit.setEnabled(True)
            self._validate()

    def _save(self):
        # ZH: 复制/校验放到后台线程，界面与其他板采集不被大记录阻塞；用 50ms 轮询取回结果（不使用假进度）。 EN: Copy/verify runs on a background thread so large records never block the UI or other boards; results are polled every 50ms without fake progress.
        if self._saved or self._empty or self._saving:
            return
        parent = self.parent_edit.text().strip()
        name = self.name_edit.text().strip()
        allow_incomplete = bool(self.incomplete_check.isChecked())
        self.result = None
        self._save_holder = {}
        self._set_saving_ui(True)
        self.status.setText(_tr("ui.rec.save.saving"))
        def work():
            try:
                self._save_holder["res"] = self.store.save_draft(self.draft_id, parent, name, allow_incomplete=allow_incomplete)
            except Exception as exc:
                self._save_holder["err"] = exc
        self._save_thread = threading.Thread(target=work, name="wb07-save-draft", daemon=True)
        self._save_thread.start()
        if self._save_poll is None:
            self._save_poll = QTimer(self)
            self._save_poll.setInterval(50)
            self._save_poll.timeout.connect(self._poll_save)
        self._save_poll.start()

    def _poll_save(self):
        thr = self._save_thread
        if thr is not None and thr.is_alive():
            return
        if self._save_poll is not None:
            self._save_poll.stop()
        self._save_thread = None
        err = self._save_holder.get("err")
        res = self._save_holder.get("res")
        self._set_saving_ui(False)
        if err is not None:
            self.status.setText(_tr("ui.rec.save.failed", _0=type(err).__name__ + ": " + str(err)))
            return
        if res is None:
            self.status.setText(_tr("ui.rec.save.failed", _0="unknown"))
            return
        self._apply_save_result(res)

    def _apply_save_result(self, res):
        self.result = res
        if res.saved:
            self._saved = True
            self.save_btn.setEnabled(False)
            self.browse_btn.setEnabled(False)
            self.parent_edit.setEnabled(False)
            self.name_edit.setEnabled(False)
            self.discard_btn.setEnabled(False)
            try:
                if self.win is not None and hasattr(self.win, "_on_recording_saved"):
                    self.win._on_recording_saved(self.draft_id, res, remember=True)
            except Exception:
                pass
            if res.status == "saved_index_pending" or res.index_pending:
                self._index_pending = True
                self.status.setText(_tr("ui.rec.save.index_pending", _0=res.index_error or "?", _1=res.target_path))
                self.retry_btn.setVisible(True)
                self.later_btn.setText(_tr("ui.update.close"))
                return
            self.status.setText(_tr("ui.rec.save.saved", _0=res.target_path))
            self._finish("saved")
            return
        if res.code in ("name_conflict", "exists", "target_exists", "parent_not_writable", "parent_missing", "path_invalid"):
            if res.suggested_name:
                self.name_edit.setText(res.suggested_name)
            self.status.setText(_tr("ui.rec.save.path_invalid", _0=res.message or res.code))
        else:
            self.status.setText(_tr("ui.rec.save.failed", _0=res.message or res.code or "failed"))
        self._validate()

    def _retry_index(self):
        try:
            res = self.store.retry_recent_index(self.draft_id)
        except Exception as exc:
            self.status.setText(_tr("ui.rec.save.failed", _0=str(exc)))
            return
        if getattr(res, "ok", False):
            self._index_pending = False
            self.status.setText(_tr("ui.rec.save.index_retry_ok", _0=getattr(res, "etag", "") or "ok"))
            self.retry_btn.setVisible(False)
            try:
                if self.win is not None and hasattr(self.win, "_refresh_recent_records"):
                    self.win._refresh_recent_records()
            except Exception:
                pass
            self._finish("saved")
        else:
            self.status.setText(_tr("ui.rec.save.index_pending", _0=getattr(res, "message", "") or getattr(res, "code", "failed"), _1=self.result.target_path if self.result else ""))

    def _discard(self):
        if self._saved:
            return
        if not self._discard_armed:
            self._discard_armed = True
            self.discard_btn.setText(_tr("ui.rec.save.discard_armed"))
            try:
                pv = self.store.discard_preview(self.draft_id)
            except Exception:
                pv = None
            if pv is not None:
                self.status.setText(_tr("ui.rec.save.discard_confirm"))
                self.status.setToolTip(_tr("ui.rec.save.confirm_discard_body", _0=pv.label or self.draft_id, _1=pv.frames, _2=format_bytes(pv.data_bytes)))
            return
        try:
            res = self.store.discard_draft(self.draft_id, confirm=True)
        except Exception as exc:
            self.status.setText(_tr("ui.rec.save.failed", _0=str(exc)))
            return
        if getattr(res, "ok", False):
            self.status.setText(_tr("ui.rec.save.discard_ok"))
            try:
                if self.win is not None and hasattr(self.win, "_on_recording_discarded"):
                    self.win._on_recording_discarded(self.draft_id, res)
            except Exception:
                pass
            self._finish("discarded")
        else:
            self.status.setText(_tr("ui.rec.save.failed", _0=getattr(res, "message", "") or getattr(res, "code", "failed")))

    def _later(self):
        self._finish("later")

    def _finish(self, outcome: str):
        if self._closed_done:
            return
        self._closed_done = True
        try:
            if self.win is not None and hasattr(self.win, "_on_recording_panel_closed"):
                self.win._on_recording_panel_closed(self.draft_id, outcome)
        except Exception:
            pass
        self.accept()

    def reject(self):
        if self._saving:
            self.status.setText(_tr("ui.rec.save.busy_close"))
            return
        if self._saved and self._index_pending:
            self._finish("saved_index_pending")
            return
        if not self._saved:
            self._finish("later")
            return
        super().reject()

    def closeEvent(self, e):
        if self._saving:
            self.status.setText(_tr("ui.rec.save.busy_close"))
            e.ignore()
            return
        if not self._closed_done and not self._saved:
            self._finish("later")
        super().closeEvent(e)


class HistoryImportDialog(QDialog):
    """ZH: 仅导入用户主动勾选的旧目录记录；只读扫描，不改写/搬移/删除源文件。 EN: Import only user-checked legacy directories; read-only scan, never rewrites, moves or deletes source files."""

    def __init__(self, win, store, root, parent=None):
        super().__init__(win if parent is None else parent)
        self.win = win; self.store = store; self.root = str(root); self.result = None
        self.setWindowTitle(_tr("ui.rec.import_title"))
        self.setModal(True)
        self.resize(680, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        hint = QLabel(_tr("ui.rec.import_hint")); hint.setWordWrap(True); hint.setObjectName("small")
        lay.addWidget(hint)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        self.status = QLabel(""); self.status.setWordWrap(True); lay.addWidget(self.status)
        row = QHBoxLayout(); row.addStretch(1)
        self.cancel_btn = QPushButton(_tr("ui.rec.save.later")); self.cancel_btn.clicked.connect(self.reject); row.addWidget(self.cancel_btn)
        self.go_btn = QPushButton(_tr("ui.rec.import_go")); self.go_btn.setObjectName("primary"); self.go_btn.clicked.connect(self._go); row.addWidget(self.go_btn)
        lay.addLayout(row)
        # ZH: 旧记录只读扫描放到后台线程，目录大时不阻塞界面；完成前禁用导入。 EN: Read-only legacy scan runs in a background thread so large folders do not block the UI; import stays disabled until finished.
        self._candidates = []
        self._scan_thread = None
        self._scan_poll = None
        self._scan_holder = {}
        self.go_btn.setEnabled(False)
        self.status.setText(_tr("ui.rec.import_scanning"))
        def work():
            try:
                self._scan_holder["scan"] = store.discover_history(self.root)
            except Exception as exc:
                self._scan_holder["err"] = exc
        self._scan_thread = threading.Thread(target=work, name="wb07-history-scan", daemon=True)
        self._scan_thread.start()
        self._scan_poll = QTimer(self)
        self._scan_poll.setInterval(50)
        self._scan_poll.timeout.connect(self._poll_scan)
        self._scan_poll.start()

    def _poll_scan(self):
        thr = self._scan_thread
        if thr is not None and thr.is_alive():
            return
        if self._scan_poll is not None:
            self._scan_poll.stop()
        self._scan_thread = None
        err = self._scan_holder.get("err")
        if err is not None:
            self.status.setText(type(err).__name__ + ": " + str(err))
            return
        scan = self._scan_holder.get("scan")
        candidates = list(getattr(scan, "candidates", []) or []) if scan is not None else []
        self._candidates = candidates
        self.list.clear()
        if not candidates:
            self.status.setText(_tr("ui.rec.pending_empty"))
            return
        for c in candidates:
            it = QListWidgetItem(f"{getattr(c, 'name', '') or Path(c.path).name} · {getattr(c, 'frames', 0)} 帧")
            it.setData(Qt.UserRole, c.path)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            it.setToolTip(c.path)
            self.list.addItem(it)
        self.go_btn.setEnabled(True)
        self.status.setText(_tr("ui.rec.import_hint"))

    def _go(self):
        paths = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.Checked:
                paths.append(it.data(Qt.UserRole))
        if not paths:
            self.status.setText(_tr("ui.rec.import_none"))
            return
        try:
            self.result = self.store.import_history(paths)
        except Exception as exc:
            self.status.setText(type(exc).__name__ + ": " + str(exc))
            return
        self.accept()


class ExitDraftsDialog(QDialog):
    """ZH: 正常退出时的未保存草稿四选一：保存后退出、保留草稿并退出、放弃并退出（需显式确认）、取消退出。 EN: Four-way exit dialog for unsaved drafts: save and exit, keep drafts and exit, discard and exit (explicit confirmation), cancel exit."""

    def __init__(self, win, pending, active, parent=None):
        super().__init__(win if parent is None else parent)
        self.win = win
        self.action = "cancel"
        self.setWindowTitle(_tr("ui.rec.exit.title"))
        self.setModal(True)
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        title = QLabel(_tr("ui.rec.exit.title")); title.setObjectName("heading")
        lay.addWidget(title)
        body = QLabel(_tr("ui.rec.exit.body")); body.setWordWrap(True)
        lay.addWidget(body)
        lines = []
        for d in list(pending or []) + list(active or []):
            st = str(getattr(d, "state", "") or "")
            src = _tr("ui.rec.save.source_sim") if str(getattr(d, "source", "")) == "sim" else _tr("ui.rec.save.source_real")
            label = str(getattr(d, "label", "") or getattr(d, "name_hint", "") or getattr(d, "draft_id", "") or "")
            frames = int(getattr(d, "frames", 0) or 0)
            size = format_bytes(int(getattr(d, "data_bytes", 0) or 0))
            state_txt = _tr("ui.rec.exit.state_interrupted") if (st == RS.STATE_INTERRUPTED or getattr(d, "incomplete", False)) else _tr("ui.rec.exit.state_ready")
            lines.append(_tr("ui.rec.exit.item", _0=label or "?", _1=src + " · " + state_txt, _2=frames, _3=size))
        self.items_label = QLabel("\n".join("• " + s for s in lines) if lines else _tr("ui.rec.pending_title"))
        self.items_label.setWordWrap(True)
        self.items_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.items_label)
        self.active_note = QLabel("")
        self.active_note.setWordWrap(True)
        self.active_note.setObjectName("small")
        if active:
            names = ", ".join(str(getattr(d, "label", "") or getattr(d, "draft_id", "") or "?") for d in active)
            self.active_note.setText(_tr("ui.rec.exit.active_note", _0=names))
        self.active_note.setVisible(bool(active))
        lay.addWidget(self.active_note)
        self.save_hint = QLabel(_tr("ui.rec.exit.save_hint")); self.save_hint.setWordWrap(True); self.save_hint.setObjectName("small")
        lay.addWidget(self.save_hint)
        self.discard_note = QLabel(_tr("ui.rec.exit.discard_note")); self.discard_note.setWordWrap(True); self.discard_note.setObjectName("small")
        lay.addWidget(self.discard_note)
        self.discard_ack = QCheckBox(_tr("ui.rec.exit.discard_ack"))
        self.discard_ack.toggled.connect(self._update)
        lay.addWidget(self.discard_ack)
        lay.addStretch(1)
        row = QHBoxLayout()
        self.save_btn = QPushButton(_tr("ui.rec.exit.save")); self.save_btn.setObjectName("primary")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(lambda checked=False: self._choose("save"))
        row.addWidget(self.save_btn)
        row.addStretch(1)
        self.keep_btn = QPushButton(_tr("ui.rec.exit.keep")); self.keep_btn.setAutoDefault(False)
        self.keep_btn.clicked.connect(lambda checked=False: self._choose("keep"))
        row.addWidget(self.keep_btn)
        self.discard_btn = QPushButton(_tr("ui.rec.exit.discard")); self.discard_btn.setAutoDefault(False); self.discard_btn.setDefault(False)
        self.discard_btn.clicked.connect(lambda checked=False: self._choose("discard"))
        row.addWidget(self.discard_btn)
        self.cancel_btn = QPushButton(_tr("ui.rec.exit.cancel")); self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self.reject)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        self._update()

    def _update(self):
        self.discard_btn.setEnabled(bool(self.discard_ack.isChecked()))

    def _choose(self, action):
        self.action = str(action or "cancel")
        self.accept()

    def reject(self):
        self.action = "cancel"
        super().reject()


class SaveAsRecordDialog(QDialog):
    """ZH: 正式记录“另存为…”：只复制到新的父目录和名称，保留源记录且绝不覆盖。 EN: Save an existing formal recording as a new copy in another parent/name; source is kept and nothing is overwritten."""

    def __init__(self, win, store, source_path, parent=None):
        super().__init__(win if parent is None else parent)
        self.win = win
        self.store = store
        self.source_path = str(source_path or "")
        self.result = None
        self._saved = False
        self._closed_done = False
        self._saving = False
        self._save_thread = None
        self._save_poll = None
        self._save_holder = {}
        self.setWindowTitle(_tr("ui.rec.save_as.title"))
        self.setModal(True)
        self.setMinimumWidth(600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(7)
        title = QLabel(_tr("ui.rec.save_as.title")); title.setObjectName("heading")
        lay.addWidget(title)
        body = QLabel(_tr("ui.rec.save_as.body")); body.setWordWrap(True)
        lay.addWidget(body)
        src = QLabel(_tr("ui.rec.save_as.source", _0=self.source_path)); src.setWordWrap(True)
        src.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(src)
        prow = QHBoxLayout()
        prow.addWidget(QLabel(_tr("ui.rec.save.parent")))
        self.parent_edit = QLineEdit()
        prow.addWidget(self.parent_edit, 1)
        self.browse_btn = QPushButton(_tr("ui.rec.save.browse")); self.browse_btn.clicked.connect(self._browse)
        prow.addWidget(self.browse_btn)
        lay.addLayout(prow)
        nrow = QHBoxLayout()
        nrow.addWidget(QLabel(_tr("ui.rec.save.name")))
        self.name_edit = QLineEdit()
        nrow.addWidget(self.name_edit, 1)
        lay.addLayout(nrow)
        self.final_label = QLabel(""); self.final_label.setWordWrap(True); self.final_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.final_label)
        self.status = QLabel(""); self.status.setWordWrap(True); self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.status)
        row = QHBoxLayout(); row.addStretch(1)
        self.cancel_btn = QPushButton(_tr("ui.prefs.cancel")); self.cancel_btn.setAutoDefault(False); self.cancel_btn.clicked.connect(self.reject)
        row.addWidget(self.cancel_btn)
        self.save_btn = QPushButton(_tr("ui.rec.save.save")); self.save_btn.setObjectName("primary"); self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        lay.addLayout(row)
        try:
            settings = getattr(win, "settings", None)
            remember = bool(settings is not None and str(settings.value("record/remember_parent", "0")).lower() in ("1", "true", "yes"))
            parent_dir = str(settings.value("record/save_parent", "") or "") if remember and settings is not None else ""
            if not parent_dir:
                from PySide6.QtCore import QStandardPaths
                parent_dir = str(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or (Path.home() / "Documents"))
        except Exception:
            parent_dir = str(Path.home() / "Documents")
        self.parent_edit.setText(parent_dir)
        try:
            src_name = Path(self.source_path).name
        except Exception:
            src_name = "recording"
        self.name_edit.setText(src_name + "_copy")
        self.parent_edit.textChanged.connect(self._validate)
        self.name_edit.textChanged.connect(self._validate)
        self._validate()

    def _browse(self):
        start = self.parent_edit.text().strip() or str(Path.home())
        p = QFileDialog.getExistingDirectory(self, _tr("ui.rec.save.choose_parent_title"), start)
        if p:
            self.parent_edit.setText(p)
            self._validate()

    def _validate(self):
        if self._saved:
            return
        parent = self.parent_edit.text().strip()
        name = self.name_edit.text().strip()
        try:
            v = self.store.validate_target(parent, name)
        except Exception as exc:
            self.status.setText(_tr("ui.rec.save.failed", _0=str(exc)))
            self.save_btn.setEnabled(False)
            return
        if v.target:
            self.final_label.setText(_tr("ui.rec.save.final_path", _0=v.target))
        else:
            self.final_label.setText("")
        if v.ok:
            self.status.setText(_tr("ui.rec.save.path_ok"))
            self.save_btn.setEnabled(True)
        else:
            msg = v.message or v.code or ""
            if v.code in ("name_conflict", "exists", "target_exists"):
                msg = _tr("ui.rec.save.name_conflict", _0=v.target or name)
                if v.suggested_name:
                    msg += " · " + _tr("ui.rec.save.suggest", _0=v.suggested_name)
            self.status.setText(_tr("ui.rec.save.path_invalid", _0=msg))
            self.save_btn.setEnabled(False)

    def _set_saving_ui(self, saving: bool) -> None:
        self._saving = bool(saving)
        self.save_btn.setEnabled(not saving)
        self.cancel_btn.setEnabled(not saving)
        self.browse_btn.setEnabled(not saving)
        self.parent_edit.setEnabled(not saving)
        self.name_edit.setEnabled(not saving)
        if not saving:
            self._validate()

    def _save(self):
        # ZH: 另存复制/校验在后台线程执行，界面保持响应；轮询取回结果。 EN: Save-as copy/verify runs on a background thread so the UI stays responsive; results are polled.
        if self._saved or self._saving:
            return
        parent = self.parent_edit.text().strip()
        name = self.name_edit.text().strip()
        self.result = None
        self._save_holder = {}
        self._set_saving_ui(True)
        self.status.setText(_tr("ui.rec.save.saving"))
        def work():
            try:
                self._save_holder["res"] = self.store.save_as(self.source_path, parent, name)
            except Exception as exc:
                self._save_holder["err"] = exc
        self._save_thread = threading.Thread(target=work, name="wb07-save-as", daemon=True)
        self._save_thread.start()
        if self._save_poll is None:
            self._save_poll = QTimer(self)
            self._save_poll.setInterval(50)
            self._save_poll.timeout.connect(self._poll_save)
        self._save_poll.start()

    def _poll_save(self):
        thr = self._save_thread
        if thr is not None and thr.is_alive():
            return
        if self._save_poll is not None:
            self._save_poll.stop()
        self._save_thread = None
        err = self._save_holder.get("err")
        res = self._save_holder.get("res")
        self._set_saving_ui(False)
        if err is not None:
            self.status.setText(_tr("ui.rec.save.failed", _0=type(err).__name__ + ": " + str(err)))
            return
        if res is None:
            self.status.setText(_tr("ui.rec.save.failed", _0="unknown"))
            return
        self._apply_save_result(res)

    def _apply_save_result(self, res):
        self.result = res
        if getattr(res, "ok", False) or getattr(res, "saved", False):
            self._saved = True
            self.save_btn.setEnabled(False)
            self.parent_edit.setEnabled(False)
            self.name_edit.setEnabled(False)
            self.browse_btn.setEnabled(False)
            self.status.setText(_tr("ui.rec.save_as.done", _0=getattr(res, "target_path", "")))
            if getattr(res, "status", "") == "saved_index_pending" or getattr(res, "index_pending", False):
                self.status.setText(_tr("ui.rec.save.index_pending", _0=getattr(res, "index_error", "") or "?", _1=getattr(res, "target_path", "")))
            try:
                if self.win is not None and hasattr(self.win, "_on_recording_saved"):
                    self.win._on_recording_saved("", res, remember=True)
            except Exception:
                pass
            self._finish()
            return
        if getattr(res, "suggested_name", ""):
            self.name_edit.setText(res.suggested_name)
        self.status.setText(_tr("ui.rec.save.failed", _0=getattr(res, "message", "") or getattr(res, "code", "failed")))
        self._validate()

    def _finish(self):
        if self._closed_done:
            return
        self._closed_done = True
        self.accept()

    def reject(self):
        if self._saving:
            self.status.setText(_tr("ui.rec.save.busy_close"))
            return
        self._closed_done = True
        super().reject()

    def closeEvent(self, e):
        if self._saving:
            self.status.setText(_tr("ui.rec.save.busy_close"))
            e.ignore()
            return
        self._closed_done = True
        super().closeEvent(e)
