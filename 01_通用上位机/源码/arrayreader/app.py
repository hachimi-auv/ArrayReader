"""Application entry: GUI, --version, --self-check, --trace, --interop."""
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
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setOrganizationName("ArrayLab")
    app.setApplicationName("ArrayReader")
    app.setApplicationVersion(APP_VERSION)
    cfg = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation) or (Path.home() / '.arrayreader'))
    cfg.mkdir(parents=True, exist_ok=True)
    settings = QSettings(str(cfg / 'settings.ini'), QSettings.IniFormat)
    win = MainWindow(settings)
    win.show()
    if "--demo" in argv:
        i = argv.index("--demo")
        if i + 1 < len(argv):
            win.open_demo_named(argv[i + 1])
    if "--open-record" in argv:
        i = argv.index("--open-record")
        if i + 1 < len(argv):
            win._load_recording(argv[i + 1])
    return app.exec()
