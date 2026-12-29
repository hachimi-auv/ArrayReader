"""ZH: 每次启动 GUI 自动检查的隔离子进程夹具；参数：settings、catalog、log、public_b64、featured_version。
EN: Isolated child-process fixture for per-launch GUI auto-check; args: settings, catalog, log, public_b64, featured_version."""
from __future__ import annotations
import base64, json, os, sys, time
from pathlib import Path
SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

settings_path, catalog_path, log_path, pub_b64, version = sys.argv[1:6]
catalog_bytes = Path(catalog_path).read_bytes()
fail = str(os.environ.get("ARRAYREADER_TEST_FAIL_FETCH", "")).lower() in ("1", "true", "yes")
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
from arrayreader import software_update as S
from arrayreader.ui import mainwindow as UI

def _log(url):
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(str(url) + "\n")

def fetcher(url):
    if str(url).endswith(".json"):
        _log(url)
        if fail:
            raise OSError("simulated offline failure")
        return catalog_bytes
    raise RuntimeError("unexpected non-catalog fetch: " + str(url))

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
qs = QSettings(settings_path, QSettings.IniFormat)
trust = {"environment": "test", "purpose": "software", "keys": {"test-software-key-1": base64.b64decode(pub_b64)}}
catalog_url = "https://updates.invalid/software/stable.json"
official = {"stable": {"url": catalog_url, "launched": True}, "beta": {"url": "", "launched": False}}
svc = S.SoftwareUpdateService(qs, Path(settings_path).parent / "swcache", host_version=UI.APP_VERSION, trust=trust,
                               fetcher=fetcher, platform_info={"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"},
                               protocol="1.0", official_sources=official)
initial_attempt = float(svc.last_attempt or 0.0)
w = UI.MainWindow(qs, software_service=svc, auto_update_check=True, poll_update_close=False)
w.resize(800, 600); w.show()
result = {"ok": False}
state = {"ticks": 0}

def finish():
    try:
        dec = svc.decision()
        result.update({"ok": True, "last_attempt": float(svc.last_attempt or 0.0), "initial_attempt": initial_attempt,
                       "state": dec.get("state"), "reason": dec.get("reason"), "error": svc.error,
                       "checking": bool(svc.checking), "allow_network": bool(svc.allow_network),
                       "dialog_open": bool(getattr(w, "_software_dialog", None)),
                       "auto_checked": bool(getattr(w, "_software_auto_checked", False))})
    finally:
        print('RESULT_JSON:' + json.dumps(result, ensure_ascii=False))
        try:
            w._closed = True
            if getattr(w, "timer", None): w.timer.stop()
            w.hide(); w.close()
            w.engine.shutdown()
        except Exception:
            pass
        app.quit()

def tick():
    state["ticks"] += 1
    changed = (float(svc.last_attempt or 0.0) != initial_attempt)
    if state["ticks"] >= 4 and not svc.checking and (changed or not svc.allow_network or not svc.source or state["ticks"] > 80):
        finish(); return
    if state["ticks"] > 160:
        finish(); return
    QTimer.singleShot(50, tick)

QTimer.singleShot(30, tick)
app.exec()
