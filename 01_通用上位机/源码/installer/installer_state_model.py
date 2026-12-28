"""ZH: Inno Setup 生命周期的一次性 Python 镜像，供真实阶段顺序测试使用（不代替实际安装）。
EN: One-shot Python mirror of the Inno Setup lifecycle for real-order stage tests (not a substitute for installing).

ZH: 关键顺序：任务页 IsUpgrade（看复制前的 EXE）→ ssInstall（冻结 {app} 的升级状态）→ 复制文件 → ssPostInstall（读冻结值）。
EN: Key order: task-page IsUpgrade (pre-copy EXE) → ssInstall (freeze the {app} upgrade state) → copy files → ssPostInstall (uses frozen value).
"""
from __future__ import annotations
import math
from pathlib import Path


def _wrapped_line_count(text, width_units, font_scale=1.0):
    "ZH: 按设计单位估算自动换行行数（CJK 双宽、其它单宽）；仅用于静态边界模型，不替代原生测量。 EN: Estimate wrapped line count in design units (CJK double-width, other single-width); used only by the static bounds model, never a substitute for native measurement."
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


class InstallerFlow:
    """ZH: 与 installer/ArrayReader.iss 的 [Code] 同语义的最小状态机。 EN: Minimal state machine mirroring the [Code] section."""

    PAGE_DIRECTIVES = {"DisableWelcomePage": "no", "DisableDirPage": "no"}
    OPTIONS_PARENT_HEIGHT = 237
    OPTIONS_LABEL_BASE_HEIGHT = 14
    OPTIONS_TASKS_BASE_TOP = 24
    OPTIONS_TASKS_BASE_HEIGHT = 205
    OPTIONS_MIN_TASKS_HEIGHT = 48
    FINISHED_PARENT_HEIGHT = 314
    FINISHED_LABEL_TOP = 76
    FINISHED_LABEL_WIDTH = 301
    FINISHED_RUNLIST_BASE_TOP = 156
    FINISHED_RUNLIST_BASE_HEIGHT = 149
    FINISHED_MIN_RUNLIST_HEIGHT = 40

    def __init__(self, app_dir, data_dir, active_language="chinesesimplified",
                 change_language_task=False, system_language="zh-CN", *,
                 desktop_shortcut=False, silent=False):
        # ZH: 位置参数保持双语02既有顺序；新增可选参数放在关键字参数之后。
        # EN: Keep the bilingual02 positional parameter order; new optional arguments are keyword-only.
        self.app_dir = Path(app_dir)
        self.data_dir = Path(data_dir)
        self.active_language = active_language
        self.change_language_task = bool(change_language_task)
        self.system_language = system_language
        self.desktop_shortcut = bool(desktop_shortcut)
        self.silent = bool(silent)
        self.frozen_upgrade = None   # None = not yet frozen | ZH: None 表示尚未冻结。
        self.copied = False
        self.cancelled = False
        self.completed = False
        self.warnings = []
        self.writes = []

    def is_upgrade_task_page(self) -> bool:
        # ZH: 任务页只有复制前的 EXE 可看（不写任何文件）。 EN: A page-time check sees only the pre-copy EXE and writes nothing.
        return (self.app_dir / "ArrayReader.exe").is_file()

    def language_task_visible(self) -> bool:
        "ZH: “同时更改软件语言”任务只在当前目标目录已有安装时显示。 EN: The change-language task is visible only when the current destination already contains an installation."
        return self.is_upgrade_task_page()

    def select_destination(self, new_app_dir) -> None:
        "ZH: 模拟返回安装位置页并改选目录；不冻结、不写文件。 EN: Model returning to Select Directory and choosing another folder; no freeze and no writes."
        self.app_dir = Path(new_app_dir)

    def enter_tasks_page(self) -> bool:
        "ZH: 模拟 CurPageChanged(wpSelectTasks)：非升级目录时取消可能残留的改语言勾选；返回任务当前状态。 EN: Mirror CurPageChanged(wpSelectTasks): a non-upgrade destination clears any leftover change-language check; returns the resulting task state."
        if not self.is_upgrade_task_page():
            self.change_language_task = False
        return self.change_language_task

    def visible_pages(self, silent=None):
        "ZH: 镜像当前脚本应显示的向导页顺序（语言选择框 + 欢迎页跳过逻辑）；静默安装无交互页。 EN: Mirror the wizard page order implied by the current script (language dialog + welcome-skip logic); a silent install has no interactive pages."
        if self.silent if silent is None else silent:
            return []
        pages = ["language", "welcome"]
        if self.is_upgrade_task_page():
            pages.remove("welcome")
        return pages + ["select_dir", "select_tasks", "ready", "installing", "finished"]

    def welcome_page_enabled(self) -> bool:
        "ZH: 显式 DisableWelcomePage=no 后全新安装可见欢迎页；升级仍按已有安装跳过。 EN: With explicit DisableWelcomePage=no fresh installs keep the welcome page; upgrades still skip it from the existing installation."
        return not self.is_upgrade_task_page()

    def directory_page_enabled(self) -> bool:
        "ZH: 显式 DisableDirPage=no 后安装位置页始终存在于交互流程（包括升级返回与已有目录预填）。 EN: With explicit DisableDirPage=no the install-location page always remains in the interactive flow, including upgrade return and previous-folder prefill."
        return True

    def options_page_layout(self, note_text, *, font_scale=1.0):
        "ZH: 镜像选项页复用顶部说明并从基准几何重排任务列表，返回父页面可用高与各控件真实矩形。 EN: Mirror the options page reusing the top description and reflowing the task list from baseline geometry; return parent height and control rectangles."
        scale = max(0.5, float(font_scale))
        lines = _wrapped_line_count(note_text, 417, scale)
        line_h = max(14, int(math.ceil(14 * scale)))
        label_h = max(self.OPTIONS_LABEL_BASE_HEIGHT, lines * line_h)
        delta = label_h - self.OPTIONS_LABEL_BASE_HEIGHT
        new_top = self.OPTIONS_TASKS_BASE_TOP + delta
        new_height = self.OPTIONS_TASKS_BASE_HEIGHT - delta
        fallback = (new_height < self.OPTIONS_MIN_TASKS_HEIGHT or
                    new_top < label_h or
                    new_top + new_height > self.OPTIONS_PARENT_HEIGHT)
        if fallback:
            label_h = self.OPTIONS_LABEL_BASE_HEIGHT
            new_top = self.OPTIONS_TASKS_BASE_TOP
            new_height = self.OPTIONS_TASKS_BASE_HEIGHT
        return {
            "parent_height": self.OPTIONS_PARENT_HEIGHT,
            "label_rect": {"x": 0, "y": 0, "w": 417, "h": label_h},
            "tasks_rect": {"x": 0, "y": new_top, "w": 417, "h": new_height},
            "label_lines": lines,
            "font_scale": scale,
            "fallback_used": bool(fallback),
            "bottom_margin": self.OPTIONS_PARENT_HEIGHT - (new_top + new_height),
        }

    def finished_page_layout(self, *, normal_completion=True, needs_restart=False, upgrade=False,
                             desktop_shortcut=False, fresh_body="", fresh_start_body="",
                             upgrade_body="", font_scale=1.0):
        "ZH: 镜像完成页仅在正常完成时覆盖成功正文、按任务选择是否提桌面快捷方式，并移动启动复选框所在列表保持底部锚定；返回矩形与是否回退。 EN: Mirror the finished page overriding the success body only on normal completion, mentioning the desktop shortcut only when selected, and shifting the launch-checkbox list with bottom anchoring; return rectangles and fallback state."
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
        "ZH: 在开始复制前的取消：不写语言文件、不动数据目录；安装中途取消的残余文件由 Inno 原生处理。 EN: Cancel before copying: write no language file and leave the data directory untouched; mid-copy cancel residue is handled natively by Inno."
        self.cancelled = True

    def ss_install(self):
        # ZH: Inno 在真正复制文件之前调用此步；此时 {app} 已是用户最后选定的目录。
        # EN: Called immediately before files are copied; {app} is already the user's final chosen directory.
        if self.cancelled:
            return
        self.frozen_upgrade = self.is_upgrade_task_page()

    def copy_payload(self):
        "ZH: 模拟复制候选负载；目标路径是文件或无法创建目录时抛出 OSError。 EN: Model copying the payload; raises OSError when the destination is a file or the directory cannot be created."
        if self.cancelled:
            return
        self.app_dir.mkdir(parents=True, exist_ok=True)
        (self.app_dir / "ArrayReader.exe").write_bytes(b"MZ fixture")
        self.copied = True

    def language_code(self) -> str:
        "ZH: 安装向导语言映射为应用语言代码。 EN: Map the setup language to the application language code."
        return "zh-CN" if self.active_language == "chinesesimplified" else "en-US"

    def _try_write(self, name: str):
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / name).write_text(self.language_code() + "\r\n", encoding="utf-8")
            self.writes.append(name)
        except OSError as exc:
            # ZH: Inno 的 SaveStringToFile 返回 false → MsgBox 警告后继续；不撤销用户设置。
            # EN: SaveStringToFile returns false → warn via MsgBox and continue; never corrupt settings or other user data.
            self.warnings.append(name + ": " + str(exc))

    def ss_post_install(self):
        "ZH: 安装后仅按冻结状态写语言交接文件；普通升级/静默默认不写，显式改语言才写一次性 override。 EN: After install only language handoff files are written from the frozen state; ordinary upgrade/silent writes nothing and only the explicit change-language choice writes a one-shot override."
        if self.cancelled:
            return
        if self.frozen_upgrade is None:
            raise RuntimeError("ssInstall did not run before ssPostInstall")
        # ZH: 必须用冻结值，绝不在复制后重新查 EXE。 EN: must use frozen value, never re-check EXE after copy.
        if not self.frozen_upgrade:
            self._try_write("install_language.txt")
        if self.frozen_upgrade and self.change_language_task:
            self._try_write("language_override.txt")
        if self.copied:
            self.completed = True
