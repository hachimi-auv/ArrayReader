"ZH: 应用程序入口：GUI、--version、--self-check、--trace、--interop。\n\nEN: Application entry: GUI, --version, --self-check, --trace, --interop."
from __future__ import annotations

import os
import sys

from .version import APP_NAME, APP_VERSION, APP_BUILD, PROTOCOL_VERSION


def _print(*a):
    try:
        print(*a)
        sys.stdout.flush()
    except Exception:
        pass


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    from . import i18n as _i18n

    # ZH: 临时 --lang 只影响本次进程；非法值不写偏好。
    # EN: Temporary --lang affects only this process; invalid values never change preferences.
    _lang_raw, _lang_given = _i18n.parse_lang_argument(argv)
    _forced_lang = _i18n.normalize_language(_lang_raw) if _lang_given is not None else None
    if _forced_lang:
        _i18n.set_language(_forced_lang)
    if "--version" in argv:
        _print(f"{APP_NAME} {APP_VERSION} ({APP_BUILD}) protocol {PROTOCOL_VERSION}")
        if "--version-out" in argv:
            p = argv[argv.index("--version-out") + 1]
            with open(p, "w", encoding="utf-8") as f:
                f.write(f"{APP_NAME} {APP_VERSION} ({APP_BUILD}) protocol {PROTOCOL_VERSION}\n")
        return 0
    if "--screenshots" in argv:
        from .shots import run_shots
        i = argv.index("--screenshots")
        out = argv[i + 1] if i + 1 < len(argv) else "screenshots"
        return run_shots(out)
    if "--self-check" in argv:
        from .selfcheck import run_selfcheck
        rp = None
        if "--report" in argv:
            rp = argv[argv.index("--report") + 1]
        return run_selfcheck(rp)
    if "--trace" in argv:
        from . import trace as tr
        i = argv.index("--trace")
        out = argv[i + 1] if i + 1 < len(argv) else "trace.jsonl"
        n = tr.write_trace(out)
        _print(f"wrote {n} host->board trace entries to {out}")
        return 0
    if "--interop" in argv:
        from . import interop
        i = argv.index("--interop")
        path = argv[i + 1]
        out = None
        if "--out" in argv:
            out = argv[argv.index("--out") + 1]
        return interop.main([path, "--out", out] if out else [path])

    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QSettings, QStandardPaths
    from .ui.mainwindow import MainWindow
    _qt_argv = [sys.argv[0]]
    _skip = False
    for _a in sys.argv[1:]:
        if _skip:
            _skip = False; continue
        if _a == '--lang':
            _skip = True; continue
        if _a.startswith('--lang='):
            continue
        _qt_argv.append(_a)
    app = QApplication.instance() or QApplication(_qt_argv)
    app.setStyle("Fusion")
    app.setOrganizationName("ArrayLab")
    app.setApplicationName("ArrayReader")
    app.setApplicationVersion(APP_VERSION)
    from .ui.branding import set_application_icon as _set_application_icon
    # ZH: 在首个主窗口创建前设置固定多尺寸应用图标（QApplication 图标，不随主题更换）。
    # EN: Set the fixed multi-size app icon before the first main window (QApplication icon; not theme-switched).
    _set_application_icon(app)
    cfg = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation) or (Path.home() / '.arrayreader'))
    cfg.mkdir(parents=True, exist_ok=True)
    settings = QSettings(str(cfg / 'settings.ini'), QSettings.IniFormat)
    win = MainWindow(settings, language=_forced_lang, auto_update_check=True)
    win.show()
    # ZH: 11：主窗口显示后挂载教程入口（欢迎页/帮助菜单/帮助页/命令面板/首次非打断提示）；定位器仅打开接线视图，不自动应用/采集。
    # EN: 11: mount tutorial entries after the window is shown (welcome/help menu/help page/command palette/first-run hint); the locator only opens wiring views and never auto-applies/starts capture.
    try:
        from .ui.tutorial import install_entry_hooks
        win._tutorial_hooks = install_entry_hooks(win, locator=getattr(win, "_tutorial_locator", None))
    except Exception:
        pass
    if "--demo" in argv:
        i = argv.index("--demo")
        if i + 1 < len(argv):
            win.open_demo_named(argv[i + 1])
    if "--open-record" in argv:
        i = argv.index("--open-record")
        if i + 1 < len(argv):
            win._load_recording(argv[i + 1])
    return app.exec()
