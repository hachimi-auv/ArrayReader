"""ZH: Inno Setup 生命周期的一次性 Python 镜像，供真实阶段顺序测试使用（不代替实际安装）。
EN: One-shot Python mirror of the Inno Setup lifecycle for real-order stage tests (not a substitute for installing).

ZH: 关键顺序：任务页 IsUpgrade（看复制前的 EXE）→ ssInstall（冻结 {app} 的升级状态）→ 复制文件 → ssPostInstall（读冻结值）。
EN: Key order: task-page IsUpgrade (pre-copy EXE) → ssInstall (freeze the {app} upgrade state) → copy files → ssPostInstall (uses frozen value).
"""
from __future__ import annotations
from pathlib import Path


class InstallerFlow:
    """ZH: 与 installer/ArrayReader.iss 的 [Code] 同语义的最小状态机。 EN: Minimal state machine mirroring the [Code] section."""
    def __init__(self, app_dir, data_dir, active_language="chinesesimplified",
                 change_language_task=False, system_language="zh-CN"):
        self.app_dir = Path(app_dir)
        self.data_dir = Path(data_dir)
        self.active_language = active_language
        self.change_language_task = bool(change_language_task)
        self.system_language = system_language
        self.frozen_upgrade = None   # None = not yet frozen | ZH: None 表示尚未冻结。
        self.copied = False
        self.warnings = []
        self.writes = []

    def is_upgrade_task_page(self) -> bool:
        # ZH: 任务页只有复制前的 EXE 可看（不写任何文件）。 EN: task page sees only the pre-copy EXE check.
        return (self.app_dir / "ArrayReader.exe").is_file()

    def ss_install(self):
        # ZH: Inno 在真正复制文件之前调用此步；此时 {app} 已是用户最后选定的目录。
        # EN: Called immediately before files are copied; {app} is already the user's final chosen directory.
        self.frozen_upgrade = self.is_upgrade_task_page()

    def copy_payload(self):
        self.app_dir.mkdir(parents=True, exist_ok=True)
        (self.app_dir / "ArrayReader.exe").write_bytes(b"MZ fixture")
        self.copied = True

    def language_code(self) -> str:
        return "zh-CN" if self.active_language == "chinesesimplified" else "en-US"

    def _try_write(self, name: str):
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / name).write_text(self.language_code() + "\r\n", encoding="utf-8")
            self.writes.append(name)
        except OSError as exc:
            # ZH: Inno 的 SaveStringToFile 返回 false → MsgBox 警告后继续；不撤销用户设置。
            # EN: SaveStringToFile returns false → warn via MsgBox and continue; never corrupt settings.
            self.warnings.append(name + ": " + str(exc))

    def ss_post_install(self):
        if self.frozen_upgrade is None:
            raise RuntimeError("ssInstall did not run before ssPostInstall")
        # ZH: 必须用冻结值，绝不在复制后重新查 EXE。 EN: must use frozen value, never re-check EXE after copy.
        if not self.frozen_upgrade:
            self._try_write("install_language.txt")
        if self.frozen_upgrade and self.change_language_task:
            self._try_write("language_override.txt")
