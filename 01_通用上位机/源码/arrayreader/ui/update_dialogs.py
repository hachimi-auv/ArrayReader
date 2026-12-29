"""ZH: 软件更新确认对话框与下载显示格式化；只负责界面，不执行安装或退出。
EN: Software-update confirmation dialog and download formatting; UI only, never installs or exits."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton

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
