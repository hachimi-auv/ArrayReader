"""ZH: 主验收01 其他缺口1 主窗口集成回归：真实 MainWindow 上第三档 download_ask 自动后台下载→非打断底栏→用户确认安装路径；
隔离签名目录/本地替身，不联网、不运行安装器、不操作真实设备；第四档退出自动安装保持禁用。
EN: Main acceptance 01 gap-1 MainWindow integration regression: real MainWindow mode-3 download_ask auto background download,
non-interrupting strip and user-confirmed install path with isolated signed catalog/doubles (no network/installer/real devices);
mode-4 unattended exit install stays disabled."""
from __future__ import annotations
import base64, hashlib, json, os, sys, tempfile, time, traceback, urllib.request
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
if str(SRC) not in sys.path: sys.path.insert(0, str(SRC))
_USERTMP = tempfile.TemporaryDirectory(prefix="ar_05ui_user_", ignore_cleanup_errors=True)
_UBASE = Path(_USERTMP.name)
for _k in "USERPROFILE HOME APPDATA LOCALAPPDATA TMP TEMP XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME".split():
    _sub = _UBASE / _k; _sub.mkdir(parents=True, exist_ok=True); os.environ[_k] = str(_sub)
os.chdir(_UBASE)

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtTest import QTest
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader import firmware as F, i18n
from arrayreader import software_update as S
from arrayreader import update_policy as UP
from arrayreader import recording_store as RS
from arrayreader.ui.update_dialogs import UpdateReadyDialog

APP = QApplication.instance() or QApplication([])
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "主验收01" / "复修01" / "05_后台更新" / "主窗口集成"
SCREEN = OUT / "screenshots"
RES = {"ok": False, "steps": {}, "version": "1.3.1", "task": "主验收01 其他缺口1 主窗口集成回归"}
KEY = Ed25519PrivateKey.generate(); PUB = KEY.public_key().public_bytes_raw(); KEY_ID = "test-software-key-1"
TRUST = {"environment": "test", "purpose": "software", "keys": {KEY_ID: PUB}}
PINST = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "installer"}
VERSION = "1.5.0"


def pump(s=0.05):
    end = time.perf_counter() + s
    while time.perf_counter() < end: APP.processEvents(); time.sleep(0.003)
    APP.processEvents()


def wait(fn, timeout=10.0):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        APP.processEvents()
        try:
            if fn(): return True
        except Exception: pass
        time.sleep(0.01)
    return False


class Reply:
    def __init__(self, data, delay=0.02):
        self.data = bytes(data); self.pos = 0; self.delay = float(delay); self.status = 200; self.headers = {"Content-Length": str(len(self.data))}
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def close(self): pass
    def getcode(self): return 200
    def read(self, n=-1):
        if self.pos >= len(self.data): return b""
        if self.delay: time.sleep(self.delay)
        take = min(65536, len(self.data) - self.pos)
        if n is not None and n >= 0: take = min(take, n)
        out = self.data[self.pos:self.pos + take]; self.pos += take; return out


class Opener:
    def __init__(self, data): self.data = bytes(data); self.opens = 0
    def open(self, url, timeout=20):
        self.opens += 1
        if str(url).endswith(".json"): return Reply(self.catalog, delay=0.0)
        return Reply(self.data, delay=0.02)
    catalog = b"{}"


@contextmanager
def fake_network(opener):
    orig = urllib.request.build_opener
    urllib.request.build_opener = lambda *a, **k: opener
    try: yield opener
    finally: urllib.request.build_opener = orig


def write_catalog(folder, data, *, url):
    folder = Path(folder); (folder / "assets").mkdir(parents=True, exist_ok=True)
    fn = "ArrayReader-%s-win-x64-setup.exe" % VERSION
    doc = {"schema": 1, "kind": "software", "channel": "stable", "sequence": 5, "issued_at": "2026-01-01T00:00:00Z",
           "expires_at": "2027-12-31T23:59:59Z", "revoked": [],
           "items": [{"id": "arrayreader", "version": VERSION, "channel": "stable", "status": "published",
                      "notes": {"zh-CN": "测试", "en-US": "test"},
                      "assets": [{"filename": fn, "url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                                  "format": "exe-installer", "os": "Windows", "arch": "x64", "install_form": "installer",
                                  "min_os": "10.0", "protocol_range": "1.0-1.0"}]}]}
    env = F.make_envelope("software", "test", KEY_ID, doc, KEY)
    p = folder / "stable.json"; p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return p


def shot(w, name):
    try:
        SCREEN.mkdir(parents=True, exist_ok=True)
        p = SCREEN / name
        if w.grab().save(str(p)): return p.name
    except Exception: pass
    return ""


def note(key, detail): RES["steps"][key] = {"ok": True, "detail": detail}


def main():
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    i18n.set_language("zh-CN")
    root = Path(tempfile.mkdtemp(prefix="ar_05ui_", dir=str(_UBASE)))
    data = bytes((i * 37 + 11) % 251 for i in range(8 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = Opener(data)
    opener.catalog = write_catalog(root / "source", data, url=url).read_bytes()
    QStandardPaths.setTestModeEnabled(True)
    qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
    clock = [time.time()]
    policy = UP.UpdatePolicy(UP.QtSettingsBackend(qs), runtime=UP.RuntimeContext(
        frozen=False, install_form="source", install_dir=str(root), registered_install_dir="",
        process_kind="gui", offline=False, is_windows=True), data_dir=root / "appdata", now_fn=lambda: clock[0])
    policy.bootstrap(); policy.apply_policy("download_ask", True)
    official = {"stable": {"url": str(root / "source" / "stable.json"), "launched": True}, "beta": {"url": "", "launched": False}}
    svc = S.SoftwareUpdateService(qs, root / "swcache", host_version=UI.APP_VERSION, trust=TRUST,
                                  platform_info=PINST, protocol="1.0", official_sources=official, now_fn=lambda: clock[0])
    store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
    w = UI.MainWindow(qs, engine=Engine(), software_service=svc, auto_update_check=False, poll_update_close=False, recording_store=store)
    w.resize(1100, 760); w.show(); pump(0.4)
    try:
        # 接线后真实主窗口必须创建协调器；策略注入使用隔离的 download_ask 授权策略，auto_update_check 仍手动触发启动检查。
        w.update_policy = policy; w._update_boot = None; w._auto_update_check_enabled = True; w._software_auto_checked = False
        bg = getattr(w, "update_background", None)
        assert bg is not None, "MainWindow did not create BackgroundUpdateCoordinator"
        strip = bg.strip()
        assert strip.parentWidget() is w and not strip.isWindow() and strip.is_non_modal(), "strip must be non-modal child of main window"
        assert bg.snapshot()["state"] == "idle" and not strip.isVisible(), "coordinator must not arm/download before startup check"
        # 安装确认/受控退出替身：记录协调器是否只调用主窗口既有入口，不运行真实安装器。
        confirm_calls = []; begin_calls = []
        w._confirm_install_ready = lambda dialog, plan, manual=False: (confirm_calls.append({"dialog": dialog, "manual": bool(manual), "plan": dict(plan)}), "later")[1]
        w._begin_install_exit = lambda plan: (begin_calls.append(dict(plan)), True)[1]
        focus0 = APP.focusWidget(); active0 = APP.activeWindow()
        ticks = {"n": 0}
        t = QTimer(w); t.timeout.connect(lambda: ticks.__setitem__("n", ticks["n"] + 1)); t.start(10)
        with fake_network(opener):
            w._software_auto_check()
            assert wait(lambda: bg.snapshot()["state"] in ("waiting_check", "downloading") or bg.snapshot()["received"] > 0, 4.0), bg.snapshot()
            assert wait(lambda: bg.snapshot()["state"] == "downloading" and bg.snapshot()["received"] > 0, 6.0), bg.snapshot()
            pump(0.08)
            snap_dl = bg.snapshot()
            assert 0 < snap_dl["received"] < snap_dl["total"], snap_dl
            assert strip.isVisible() and strip.parentWidget() is w and strip.is_non_modal() and not strip.isWindow()
            assert APP.activeModalWidget() is None and not any(isinstance(x, QDialog) and x.isVisible() for x in APP.topLevelWidgets()), "background download must not open a modal dialog"
            assert strip.progress_bar.isVisible() and strip.btn_cancel.isVisible(), "progress/cancel must be visible in strip"
            shot(w, "05_mainwindow_background_downloading.png")
            note("mainwindow_download_ask_auto_download_nonmodal_progress", {"state": snap_dl["state"], "received": snap_dl["received"], "total": snap_dl["total"], "strip_child": True, "non_modal": True, "no_modal_dialog": True, "opens": opener.opens})
            assert wait(lambda: bg.snapshot()["state"] == "ready" and bg.snapshot()["prompt_shown"], 10.0), bg.snapshot()
            pump(0.15)
            snap_rdy = bg.snapshot(); plan = bg.ready_plan()
            assert plan and plan.get("identity") and Path(plan["installer_path"]).is_file(), "verified cache plan/file missing"
            assert hashlib.sha256(Path(plan["installer_path"]).read_bytes()).hexdigest() == hashlib.sha256(data).hexdigest()
            assert strip.isVisible() and strip.btn_install.isVisible() and strip.btn_later.isVisible() and strip.btn_open_folder.isVisible()
            assert "更新已下载" in strip.lbl_summary.text(), strip.lbl_summary.text()
            assert strip.is_non_modal() and not strip.isWindow() and strip.parentWidget() is w and APP.activeModalWidget() is None
            assert confirm_calls == [] and begin_calls == [], "ready prompt must never auto-confirm or auto-install"
            assert APP.focusWidget() is focus0 and APP.activeWindow() is active0, (APP.focusWidget(), focus0, APP.activeWindow(), active0)
            before_t = ticks["n"]; pump(0.16); assert ticks["n"] > before_t + 3, "event loop must remain responsive with strip shown"
            shot(w, "05_mainwindow_update_downloaded_nonmodal.png")
            note("mainwindow_downloaded_prompt_noninterrupting", {"summary": strip.lbl_summary.text(), "identity": plan.get("identity"), "cache_file": Path(plan["installer_path"]).name, "non_modal": True, "focus_preserved": APP.focusWidget() is focus0, "no_auto_install": True, "opens": opener.opens})
            # 点击底栏“安装”：只调用主窗口既有 _confirm_install_ready(None, fresh, manual=False)；这里替身返回 later，验证不直接启动安装。
            QTest.mouseClick(strip.btn_install, Qt.LeftButton); pump(0.25)
            assert len(confirm_calls) == 1, confirm_calls
            cc = confirm_calls[0]
            assert cc["dialog"] is None and cc["manual"] is False and cc["plan"].get("identity") == plan.get("identity"), cc
            assert begin_calls == [], "later choice must not begin install exit"
            assert bg.snapshot()["state"] in ("later", "ready") and not strip.isVisible(), bg.snapshot()
            note("mainwindow_install_button_uses_existing_confirm_only", {"confirm_calls": len(confirm_calls), "manual": False, "dialog": None, "begin_calls": 0, "state_after_later": bg.snapshot()["state"], "cache_kept": Path(plan["installer_path"]).is_file()})
            # 第四档：退出自动安装仍禁用（策略降级为 download_ask；协调器从不自动调用安装/退出）。
            res4 = policy.apply_policy(UP.MODE_UPDATE_ON_EXIT, True); pump(0.1)
            eff4 = policy.effective()
            assert eff4.mode == UP.MODE_DOWNLOAD_ASK, ("mode 4 must fall back to download_ask", eff4.mode)
            assert len(begin_calls) == 0, "no unattended install/exit may start"
            note("fourth_mode_exit_install_remains_disabled", {"applied": getattr(res4, "ok", None), "effective_mode": eff4.mode, "fallback_from": getattr(eff4, "fallback_from", None), "begin_calls": 0})
            t.stop()
        # closeEvent 应停止协调器（停定时器/清理在途/隐藏提示）；已下载缓存保留。
        cached = Path(plan["installer_path"]) if plan else None
        w.close(); pump(0.35)
        assert bg.snapshot()["shutdown"] is True, bg.snapshot()
        assert cached is None or cached.is_file(), "shutdown must not delete existing verified cache"
        note("close_shuts_down_coordinator_keeps_cache", {"shutdown": True, "cache_kept": cached is None or cached.is_file()})
        RES["ok"] = True
    except Exception:
        RES["error"] = traceback.format_exc()[-4000:]
        traceback.print_exc()
    finally:
        try:
            w._closed = True; w.timer.stop(); w.close(); pump(0.25)
        except Exception: pass
        try: w.engine.shutdown()
        except Exception: pass
        try: (OUT / "result.json").write_text(json.dumps(RES, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception: pass
    ok = bool(RES.get("ok"))
    print("S05_UI_REG" + ("_OK" if ok else "_FAIL"), json.dumps({"steps": list(RES["steps"].keys()), "error": (RES.get("error") or "")[:500]}, ensure_ascii=False), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
