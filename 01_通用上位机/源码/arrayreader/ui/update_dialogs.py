"""ZH: 软件更新确认对话框与下载显示格式化；只负责界面，不执行安装或退出。
EN: Software-update confirmation dialog and download formatting; UI only, never installs or exits."""
from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit, QWidget

from ..i18n import tr as _tr


def format_bytes(value) -> str:
    "ZH: 将字节数格式化为紧凑可读文本；无效或不大于零按 0 处理。 EN: Format bytes as compact readable text; invalid or non-positive values count as 0."
    try:
        n = max(0, int(value or 0))
    except Exception:
        n = 0
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    if n < 1024 * 1024 * 1024:
        return "%.1f MB" % (n / (1024.0 * 1024.0))
    return "%.2f GB" % (n / (1024.0 * 1024.0 * 1024.0))


def format_rate(bytes_per_second) -> str:
    "ZH: 字节/秒网速文本；无有效速率时返回空串，不显示伪造速度。 EN: Bytes/second speed text; empty when no valid rate, never a fabricated speed."
    try:
        v = float(bytes_per_second)
    except Exception:
        return ""
    if v <= 0:
        return ""
    return format_bytes(v) + "/s"


class UpdateReadyDialog(QDialog):
    """ZH: “更新已准备好”确认框：退出并安装 / 稍后 / 打开所在文件夹；Esc 或关闭按稍后处理。
    EN: “Update is ready” confirmation: Exit and install / Later / Open folder; Esc or close means Later."""

    def __init__(self, parent, *, current_version: str = "", target_version: str = "", active_warning: str = "",
                 title: str | None = None, body: str | None = None, install_label: str | None = None,
                 later_label: str | None = None, show_folder: bool = True):
        super().__init__(parent)
        self.setModal(True)
        self.setWindowTitle(title or _tr("ui.update.install_ready.title"))
        try:
            pw = int(parent.width()) if parent is not None else 520
        except Exception:
            pw = 520
        self.setMinimumWidth(max(360, min(560, pw - 80)))
        self.choice = "later"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        title_label = QLabel(title or _tr("ui.update.install_ready.title"))
        title_label.setObjectName("section")
        title_label.setStyleSheet("font-weight:600;")
        lay.addWidget(title_label)
        body_text = body if body is not None else _tr("ui.update.install_ready.body", _0=str(current_version), _1=str(target_version))
        self.body_label = QLabel(body_text)
        self.body_label.setWordWrap(True)
        self.body_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.body_label)
        self.warning_label = QLabel(active_warning or "")
        self.warning_label.setWordWrap(True)
        self.warning_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.warning_label.setVisible(bool(active_warning))
        lay.addWidget(self.warning_label)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_folder = QPushButton(_tr("ui.update.install_ready.open_folder"))
        self.btn_folder.setAutoDefault(False)
        self.btn_folder.setAccessibleName(_tr("ui.update.install_ready.open_folder"))
        self.btn_folder.clicked.connect(lambda: self._choose("folder"))
        row.addWidget(self.btn_folder)
        self.btn_folder.setVisible(bool(show_folder))
        row.addStretch(1)
        self.btn_later = QPushButton(later_label or _tr("ui.update.install_ready.later"))
        self.btn_later.setAutoDefault(False)
        self.btn_later.setAccessibleName(_tr("ui.update.install_ready.later"))
        self.btn_later.clicked.connect(lambda: self._choose("later"))
        row.addWidget(self.btn_later)
        self.btn_install = QPushButton(install_label or _tr("ui.update.install_ready.exit_install"))
        self.btn_install.setObjectName("primary")
        self.btn_install.setAutoDefault(False)
        self.btn_install.setAccessibleName(_tr("ui.update.install_ready.exit_install"))
        self.btn_install.clicked.connect(lambda: self._choose("install"))
        row.addWidget(self.btn_install)
        lay.addLayout(row)
        self.btn_install.setFocus()

    def _choose(self, choice: str):
        self.choice = choice
        self.accept()

    def keyPressEvent(self, e):
        "ZH: Esc 等同稍后，不触发安装。 EN: Esc behaves as Later and never triggers installation."
        if e.key() == Qt.Key_Escape:
            self.choice = "later"
            self.reject()
            return
        super().keyPressEvent(e)

    def closeEvent(self, e):
        "ZH: 关闭窗口同样按稍后处理。 EN: Closing the window also counts as Later."
        if self.choice == "later":
            self.choice = "later"
        super().closeEvent(e)

    def reject(self):
        self.choice = "later"
        super().reject()

class HandoffBlockedDialog(QDialog):
    """ZH: 更新交接受阻对话框：普通冲突用本地化说明，技术信息放入可复制详情；提供“重新检测”和“查看详情”；不删除锁、不杀进程、不启动安装器。
    EN: Blocked handoff dialog: localised summary for ordinary conflicts, copyable technical details, and Re-check / View details actions; never deletes locks, terminates processes or starts an installer."""

    def __init__(self, parent, *, inspection: dict, message: str, technical: str = "", title: str | None = None):
        super().__init__(parent)
        self.setModal(True)
        self.choice = "close"
        self.inspection = dict(inspection or {})
        self.technical_text = str(technical or "")
        self.setWindowTitle(title or _tr("ui.update.handoff.title"))
        try:
            pw = int(parent.width()) if parent is not None else 640
        except Exception:
            pw = 640
        self.setMinimumWidth(max(420, min(680, pw - 100)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)
        self.title_label = QLabel(title or _tr("ui.update.handoff.title"))
        self.title_label.setStyleSheet("font-weight:600;")
        lay.addWidget(self.title_label)
        self.message_label = QLabel(str(message or ""))
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.message_label.setObjectName("updateHandoffMessage")
        lay.addWidget(self.message_label)
        self.details_panel = QWidget(self)
        dl = QVBoxLayout(self.details_panel)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(4)
        copy_row = QHBoxLayout()
        copy_row.setContentsMargins(0, 0, 0, 0)
        self.btn_copy = QPushButton(_tr("ui.update.handoff.copy"))
        self.btn_copy.setAutoDefault(False)
        self.btn_copy.setAccessibleName(_tr("ui.update.handoff.copy"))
        self.btn_copy.clicked.connect(self._copy_details)
        copy_row.addWidget(self.btn_copy)
        copy_row.addStretch(1)
        dl.addLayout(copy_row)
        self.details_edit = QPlainTextEdit(self.details_panel)
        self.details_edit.setObjectName("updateHandoffDetails")
        self.details_edit.setReadOnly(True)
        self.details_edit.setPlainText(self.technical_text)
        self.details_edit.setAccessibleName(_tr("ui.update.handoff.technical"))
        self.details_edit.setMinimumHeight(170)
        dl.addWidget(self.details_edit)
        self.details_panel.setVisible(False)
        lay.addWidget(self.details_panel)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_recheck = QPushButton(_tr("ui.update.handoff.recheck"))
        self.btn_recheck.setObjectName("primary")
        self.btn_recheck.setAutoDefault(False)
        self.btn_recheck.setAccessibleName(_tr("ui.update.handoff.recheck"))
        self.btn_recheck.clicked.connect(lambda: self._choose("recheck"))
        row.addWidget(self.btn_recheck)
        self.btn_details = QPushButton(_tr("ui.update.handoff.details"))
        self.btn_details.setAutoDefault(False)
        self.btn_details.setAccessibleName(_tr("ui.update.handoff.details"))
        self.btn_details.clicked.connect(self._toggle_details)
        row.addWidget(self.btn_details)
        row.addStretch(1)
        self.btn_close = QPushButton(_tr("ui.update.handoff.close"))
        self.btn_close.setAutoDefault(False)
        self.btn_close.setAccessibleName(_tr("ui.update.handoff.close"))
        self.btn_close.clicked.connect(lambda: self._choose("close"))
        row.addWidget(self.btn_close)
        lay.addLayout(row)

    def _choose(self, choice: str):
        self.choice = choice
        self.accept()

    def _toggle_details(self):
        show = not self.details_panel.isVisible()
        self.details_panel.setVisible(show)
        self.btn_details.setText(_tr("ui.update.handoff.collapse_details" if show else "ui.update.handoff.details"))
        self.adjustSize()

    def _copy_details(self):
        try:
            QApplication.clipboard().setText(self.technical_text)
        except Exception:
            pass

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.choice = "close"
            self.reject()
            return
        super().keyPressEvent(e)

