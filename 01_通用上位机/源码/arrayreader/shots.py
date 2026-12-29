"ZH: 打包应用程序的无头屏幕截图/证据生成器。\n\n运行：ArrayReader.exe --screenshots <目录>\n它仅使用模拟设备；未枚举或打开任何串行端口。\n\nEN: Headless screenshot/evidence generator for the packaged app.\n\nRun:  ArrayReader.exe --screenshots <dir>\nIt uses only simulated devices; no serial port is enumerated or opened."
from __future__ import annotations

import os
import time
from pathlib import Path


def _pump(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def run_shots(outdir) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QSettings, QTemporaryDir
    from .ui.mainwindow import (MainWindow, PAGE_HEAT, PAGE_TREND, PAGE_HEALTH,
                                PAGE_DIAG, PAGE_FW, PAGE_HELP, PAGE_WELCOME)
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    td = QTemporaryDir()
    s = QSettings(td.path() + "/shots.ini", QSettings.IniFormat)
    w = MainWindow(s, auto_update_check=False, poll_update_close=False)
    w.resize(1366, 768)
    w.show()
    _pump(app, 0.2)
    w.grab().save(str(out / "01_welcome_1366x768.png"))

    # two simulated boards: dual-port L1 + second L1 | ZH: 两个模拟板：双端口 L1 + 第二个 L1
    w._add_sim_preset("l1_dual")
    w._add_sim_preset("l1_b")
    end = time.monotonic() + 4
    while time.monotonic() < end and len(w.engine.boards) < 2:
        app.processEvents(); time.sleep(0.01)
    keys = list(w.engine.boards)
    b0 = w.engine.boards[keys[0]]; b1 = w.engine.boards[keys[1]]
    w._select_board(keys[0]); w._load_capture_controls(keys[0])
    w.engine.start_capture(keys[0], 2, False, 500000)
    w.engine.start_capture(keys[1], 2, False, 500000)
    end = time.monotonic() + 3
    while time.monotonic() < end and (b0.state != "capturing" or b1.state != "capturing"):
        app.processEvents(); time.sleep(0.01)
    _pump(app, 0.8)
    w._set_page(PAGE_HEAT)
    _pump(app, 0.2)
    w.grab().save(str(out / "02_heat_live_graphite_1366x768.png"))

    for name, width, height, theme in (
            ("03_heat_paper_1366x768_100", 1366, 768, "paper"),
            ("04_heat_lavender_1093x614_125eq", 1093, 614, "lavender"),
            ("05_heat_ocean_911x512_150eq", 911, 512, "ocean"),
            ("06_heat_contrast_1280x720", 1280, 720, "contrast"),
            ("07_heat_1920x1080", 1920, 1080, "graphite"),
            ("08_heat_4k_3840x2160", 3840, 2160, "paper"),
            ("09_heat_contrast_light_1152x650", 1152, 650, "contrast-light")):
        w.resize(width, height)
        w._apply_theme(theme, persist=False)
        _pump(app, 0.25)
        w.grab().save(str(out / (name + ".png")))

    # narrow screen: side auto-collapsed and log hidden | ZH: 窄屏：侧边自动折叠并隐藏日志
    w.resize(800, 480); w._apply_theme("graphite", persist=False)
    w._side_override = None; w._log_override = None
    w._arrange(); _pump(app, 0.2)
    w.grab().save(str(out / "10_narrow_800x480.png"))
    w._log_override = True; w._arrange(); _pump(app, 0.15)
    w.grab().save(str(out / "11_narrow_log_open_800x480.png"))
    w._log_override = None; w._arrange()

    w.resize(1920, 1080); w._apply_theme("graphite", persist=False); _pump(app, 0.2)
    for pageno, fname in ((PAGE_TREND, "12_trend_1920x1080"),
                          (PAGE_HEALTH, "13_health_1920x1080"),
                          (PAGE_DIAG, "14_diagnostics_1920x1080"),
                          (PAGE_FW, "15_firmware_1920x1080"),
                          (PAGE_HELP, "16_help_1920x1080")):
        w._set_page(pageno); _pump(app, 0.2)
        w.grab().save(str(out / (fname + ".png")))

    # stop live capture before demos | ZH: 在演示之前停止实时捕捉
    w.engine.stop_capture(keys[0]); w.engine.stop_capture(keys[1]); _pump(app, 0.4)

    w.resize(1366, 768); w._apply_theme("paper", persist=False)
    w.open_demo_named("sim_24x40_both.bin"); _pump(app, 0.15)
    w.heat.select(0, 0); w.refresh(); _pump(app, 0.1)
    w.grab().save(str(out / "17_demo_24x40_R1C1_1366x768.png"))
    w.heat.select(23, 36); w.refresh(); _pump(app, 0.1)
    w.grab().save(str(out / "18_demo_24x40_R24C37_1366x768.png"))
    w.heat.select(23, 39); w.refresh(); _pump(app, 0.1)
    w.grab().save(str(out / "19_demo_24x40_last3_quality_1366x768.png"))
    w._demo_toggle_direction(); w.refresh(); _pump(app, 0.15)
    w.grab().save(str(out / "20_demo_24x40_REV_1366x768.png"))
    w.open_demo_named("dialogue.bin"); _pump(app, 0.15)
    w.grab().save(str(out / "21_demo_dialogue_1366x768.png"))
    w._exit_replay(); _pump(app, 0.1)
    w.close()
    return 0
