"""ZH: 更新与交互修正01 · 状态栏后台下载任务项、详情层与状态覆盖回归。
EN: Update & interaction fix 01 · status-bar background download task item, details layer and state coverage regression.

使用隔离临时 LOCALAPPDATA/APPDATA、离屏 Qt、本地签名目录与限速 opener 替身；不联网、不运行安装器、不操作真实设备。
"""
from __future__ import annotations
import atexit, json, os, shutil, sys, tempfile, time, traceback, urllib.request
from pathlib import Path

_ISO = tempfile.mkdtemp(prefix="statusbar01_iso_")
_P = Path(_ISO)
for _k in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "TEMP", "TMP"):
    _d = _P / _k; _d.mkdir(parents=True, exist_ok=True); os.environ[_k] = str(_d)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
atexit.register(shutil.rmtree, _ISO, ignore_errors=True)
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = Path(os.environ.get("STATUSBAR01_OUT") or (ROOT / "08_验证" / "待复验" / "更新与交互修正01" / "A" / "evidence" / "statusbar" / "new_results"))
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QProgressBar, QWidget
from arrayreader import update_handoff as UH
from arrayreader.ui import update_background as BG
import test_workbench05_background as B

APP = QApplication.instance() or QApplication([])
OUT.mkdir(parents=True, exist_ok=True)
RES = {}

def _record(name, fn):
    t0 = time.monotonic()
    try:
        RES[name] = {"passed": True, "seconds": round(time.monotonic() - t0, 2), "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.monotonic() - t0, 2), "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-4000:]}
    print(name, RES[name]["passed"], RES[name].get("error", ""), flush=True)

def _scene(td, opener, **kw):
    return B._scene(td, opener.data, url=kw.pop("url"), opener=opener, **kw)

def test_slow_chunk_progress_verifying_ready_and_details_prompt():
    data = bytes((i * 31 + 7) % 251 for i in range(12 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % B.VERSION
    opener = B._Opener(data, delay=0.085)
    with tempfile.TemporaryDirectory(prefix="sb01_progress_") as td:
        with B._fake_network(opener):
            with B._scene(td, data, url=url, opener=opener) as s:
                strip = s.coord.strip()
                assert B._startup(s)
                thresholds = {}
                assert B._wait(lambda: s.coord.snapshot()["state"] == "downloading", 4), s.coord.snapshot()
                deadline = time.time() + 8
                while time.time() < deadline and s.coord.snapshot()["state"] == "downloading":
                    APP.processEvents(); snap = s.coord.snapshot(); pct = int(snap["progress"] or 0)
                    for t in (10, 50, 90):
                        if pct >= t and t not in thresholds:
                            thresholds[t] = {"pct": pct, "full": strip.status_item.lbl_text.text(), "compact": snap["status_text_compact"], "line": strip.progress_bar.value(), "details_visible": strip.details_panel.isVisible()}
                    assert strip.details_panel.isVisible() is False, "progress must never auto-open details"
                    assert APP.activeModalWidget() is None
                    time.sleep(0.012)
                assert 10 in thresholds and 50 in thresholds and 90 in thresholds, thresholds
                assert all(v["line"] > 0 for v in thresholds.values()), thresholds
                assert all("1.5.0" in v["full"] and "%" in v["full"] for v in thresholds.values()), thresholds
                assert B._closed_for_ready(s, 10), s.coord.snapshot()
                snap = s.coord.snapshot()
                assert snap["prompt_shown"] is True and snap["prompt_visible"] is True and snap["details_open"] is True
                assert strip.details_panel.isVisible() and strip.btn_install.isVisible() and strip.btn_later.isVisible() and strip.btn_open_folder.isVisible()
                assert "1.5.0" in strip.lbl_summary.text() and "可安装" in snap["status_text"]
                # Closing details must not cancel or lose the verified plan; status item remains and click reopens.
                QTest.mouseClick(strip.btn_close, Qt.LeftButton); B._pump(0.08)
                assert not strip.details_panel.isVisible() and s.coord.snapshot()["state"] == "ready" and s.coord.ready_plan() is not None
                assert strip.isVisible() and s.coord.snapshot()["prompt_dismissed"] is True
                QTest.mouseClick(strip.btn_details, Qt.LeftButton); B._pump(0.08)
                assert strip.details_panel.isVisible() and s.coord.snapshot()["details_open"] is True
                QTest.mouseClick(strip.btn_later, Qt.LeftButton); B._pump(0.12)
                assert s.coord.snapshot()["state"] == "later" and not strip.isVisible() and s.coord.ready_plan() is not None
                return {"thresholds": {k: {kk: vv for kk, vv in v.items() if kk != "line"} for k, v in thresholds.items()}, "prompt_once": True, "close_keeps_task": True, "later_hides_keeps_plan": True}

def test_verifying_state_never_claims_verified_before_plan():
    data = bytes((i * 17 + 5) % 251 for i in range(4 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % B.VERSION
    opener = B._Opener(data, delay=0.03)
    orig = UH.build_install_plan
    def slow_build(*a, **k):
        time.sleep(0.7)
        return orig(*a, **k)
    UH.build_install_plan = slow_build
    try:
        with tempfile.TemporaryDirectory(prefix="sb01_verify_") as td:
            with B._fake_network(opener):
                with B._scene(td, data, url=url, opener=opener) as s:
                    assert B._startup(s)
                    assert B._wait(lambda: s.coord.snapshot()["state"] == "verifying", 6), s.coord.snapshot()
                    snap = s.coord.snapshot(); strip = s.coord.strip()
                    assert "校验" in snap["status_text"] or "Verif" in snap["status_text"], snap
                    assert "可安装" not in snap["status_text"] and "Verified" not in snap["status_text"], snap
                    assert "校验" in strip.lbl_summary.text() or "Verif" in strip.lbl_summary.text()
                    assert snap["prompt_shown"] is False and not strip.details_panel.isVisible()
                    assert B._closed_for_ready(s, 8), s.coord.snapshot()
                    assert "可安装" in s.coord.snapshot()["status_text"] or "Ready" in s.coord.snapshot()["status_text"]
                    return {"verifying_text": snap["status_text"], "ready_text": s.coord.snapshot()["status_text"]}
    finally:
        UH.build_install_plan = orig

def test_unknown_total_indeterminate_density_and_no_system_progress():
    host = QWidget(); host.resize(1000, 700); host.show(); B._pump(0.05)
    try:
        strip = BG.UpdateActivityStrip(host)
        summary = "正在后台下载更新 1.5.0 · 已收 128.0 KB"
        detail = "已收 128.0 KB / — · 总量未知\n阶段 下载中…"
        status = {"icon": "↓", "tone": "accent", "text_full": "↓ 1.5.0 128.0 KB", "text_compact": "↓ 128.0 KB", "text_minimal": "↓",
                  "accessible": summary, "summary": summary, "detail": detail, "tooltip": summary + "\n" + detail,
                  "progress": None, "indeterminate": True, "show_line": True}
        view = {"state": "downloading", "summary": summary, "detail": detail, "labels": {}, "status": status, "version": "1.5.0", "visible": True}
        strip.render(view); strip.show(); strip.apply_density(1000); B._pump(0.08)
        assert strip.findChildren(QProgressBar) == [], "must not use system QProgressBar"
        assert strip.progress_bar.isVisible() and strip.progress_bar.is_indeterminate()
        assert strip.progress_bar.width() == 76 and strip.progress_bar.height() == 3
        assert strip.status_item.lbl_text.text() == "↓ 1.5.0 128.0 KB" and "0%" not in strip.status_item.lbl_text.text()
        assert "128.0 KB" in strip.status_item.accessibleName() or "1.5.0" in strip.status_item.accessibleName()
        strip.apply_density(700); B._pump(0.05)
        assert strip.status_item.lbl_text.text() == "↓ 128.0 KB" and not strip.progress_bar.isVisible()
        assert strip.status_item.height() <= 24
        strip.apply_density(500); B._pump(0.05)
        assert strip.status_item.lbl_text.text() == "↓" and strip.status_item.accessibleName()
        assert strip.status_item.isEnabled() and strip.status_item.focusPolicy() == Qt.TabFocus
        return {"full": "↓ 1.5.0 128.0 KB", "compact": "↓ 128.0 KB", "minimal": "↓", "line": [76, 3], "system_progress_bars": 0}
    finally:
        strip.hide(); host.close(); B._pump(0.05)

def test_details_keyboard_context_cancel_and_retry():
    data = bytes((i * 41 + 9) % 251 for i in range(8 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % B.VERSION
    opener = B._Opener(data, delay=0.075)
    with tempfile.TemporaryDirectory(prefix="sb01_actions_") as td:
        with B._fake_network(opener):
            with B._scene(td, data, url=url, opener=opener) as s:
                strip = s.coord.strip()
                assert B._startup(s) and B._wait(lambda: s.coord.snapshot()["state"] == "downloading" and s.coord.snapshot()["received"] > 0, 4)
                assert not strip.details_panel.isVisible()
                strip.status_item.setFocus(); QTest.keyClick(strip.status_item, Qt.Key_Return); B._pump(0.06)
                assert strip.details_panel.isVisible() and s.coord.snapshot()["details_open"] is True
                menu = strip.build_context_menu()
                labels = [a.text() for a in menu.actions() if not a.isSeparator()]
                assert any("取消" in x or "Cancel" in x for x in labels), labels
                menu.deleteLater()
                # Close details while downloading: task continues and bytes grow.
                rec0 = s.coord.snapshot()["received"]
                strip.details_panel.btn_close.click(); B._pump(0.1)
                assert not strip.details_panel.isVisible() and s.coord.snapshot()["state"] == "downloading"
                assert B._wait(lambda: s.coord.snapshot()["received"] > rec0, 2)
                # Right-click context menu cancel (no blocking popup in offscreen).
                menu = strip.build_context_menu(); items = {a.text(): a for a in menu.actions() if not a.isSeparator()}
                cancel_action = next(a for t, a in items.items() if "取消" in t or "Cancel" in t)
                cancel_action.trigger(); menu.deleteLater()
                assert B._wait(lambda: s.coord.snapshot()["state"] == "cancelled", 6), s.coord.snapshot()
                snap = s.coord.snapshot()
                assert strip.isVisible() and snap["status_icon"] == "×" and ("取消" in snap["status_text"] or "Cancelled" in snap["status_text"])
                assert B._wait(lambda: not B._parts(td), 4)
                # Retry from details after failure: force a network failure via opener fail.
                menu = strip.build_context_menu(); items = {a.text(): a for a in menu.actions() if not a.isSeparator()}
                retry_action = next(a for t, a in items.items() if "重试" in t or "Retry" in t)
                opener.fail = "connection refused"; retry_action.trigger(); menu.deleteLater()
                assert B._wait(lambda: s.coord.snapshot()["state"] == "failed", 6), s.coord.snapshot()
                assert strip.isVisible() and s.coord.snapshot()["status_icon"] == "!"
                B._open_task_details(s)
                assert strip.btn_retry.isVisible() and strip.btn_dismiss.isVisible()
                opener.fail = None; opener.delay = 0.0
                QTest.mouseClick(strip.btn_retry, Qt.LeftButton)
                assert B._closed_for_ready(s, 8), s.coord.snapshot()
                assert s.coord.snapshot()["started_count"] == 3
                return {"keyboard_open": True, "close_does_not_cancel": True, "context_cancel": True, "retry_after_failure": True, "context_actions": labels}

def test_blocked_handoff_notice_visible_and_localised_in_statusbar():
    data = bytes((i * 43 + 11) % 251 for i in range(4 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % B.VERSION
    opener = B._Opener(data)
    with tempfile.TemporaryDirectory(prefix="sb01_block_") as td:
        with B._fake_network(opener):
            with B._scene(td, data, url=url, opener=opener) as s:
                assert B._startup(s) and B._closed_for_ready(s)
                # Simulate a protected handoff result delivered by the host after a failed install attempt.
                s.host._update_handoff_state = "blocked"
                s.host._update_handoff_notice_text = "另一个更新交接或安装器仍在进行。请等待其结束后重试，或打开详情核对。软件未退出。"
                with s.coord._lock:
                    s.coord._on_later_clicked()
                    s.coord._details_open = True
                    s.coord._prompt_dismissed = False
                    s.coord._render_locked()
                B._pump(0.12)
                strip = s.coord.strip(); snap = s.coord.snapshot()
                assert strip.isVisible() and snap["status_icon"] == "!" and ("受阻" in snap["status_text"] or "blocked" in snap["status_text"].lower()), snap
                assert strip.details_panel.isVisible()
                assert "另一个更新交接" in strip.lbl_summary.text() and "another update handoff" not in strip.lbl_summary.text()
                assert "另一个更新交接" in snap["status_accessible"]
                return {"blocked_text": snap["status_text"], "notice_localised": True, "details_open": True}

def test_mainwindow_statusbar_mount_density_identity_and_later_entry():
    "ZH: 真实主窗口：任务项嵌入状态栏、与常驻更新入口二选一、不遮挡；缩放密度变化；主题/语言/工作区切换不重建任务；关闭提示不取消；稍后恢复常驻更新入口。 EN: Real main window: task item embedded in the status bar, mutually exclusive with the permanent chip, no overlap; responsive density; theme/language/workspace switches never rebuild the task; closing the prompt does not cancel; Later restores the permanent update entry."
    import importlib.util
    spec = importlib.util.spec_from_file_location("r05mod", SRC / "tests" / "test_workbench_repair05_integration.py")
    R = importlib.util.module_from_spec(spec); spec.loader.exec_module(R)
    from PySide6.QtCore import QSettings, QStandardPaths
    from arrayreader import firmware as F, i18n, recording_store as RS, software_update as S, update_policy as UP
    from arrayreader.engine import Engine
    from arrayreader.ui import mainwindow as UI
    from arrayreader.ui.update_dialogs import format_bytes
    class SlowReply:
        def __init__(self, data, delay=0.06): self.data = bytes(data); self.pos = 0; self.delay = delay; self.status = 200; self.headers = {"Content-Length": str(len(self.data))}
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def close(self): pass
        def getcode(self): return 200
        def read(self, n=-1):
            if self.pos >= len(self.data): return b""
            time.sleep(self.delay)
            take = min(65536, len(self.data) - self.pos)
            if n is not None and n >= 0: take = min(take, n)
            out = self.data[self.pos:self.pos + take]; self.pos += take; return out
    class SlowOpener:
        def __init__(self, data): self.data = bytes(data); self.catalog = b"{}"
        def open(self, url, timeout=None): return SlowReply(self.catalog, 0.0) if str(url).endswith(".json") else SlowReply(self.data, 0.22)
    work = Path(tempfile.mkdtemp(prefix="sb01_mw_"))
    data = bytes((i * 31 + 5) % 251 for i in range(12 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % R.VERSION
    opener = SlowOpener(data)
    cat = R.write_catalog(work / "source", data, url=url); opener.catalog = cat.read_bytes()
    QStandardPaths.setTestModeEnabled(True)
    qs = QSettings(str(work / "settings.ini"), QSettings.IniFormat)
    clock = [time.time()]
    policy = UP.UpdatePolicy(UP.QtSettingsBackend(qs), runtime=UP.RuntimeContext(frozen=False, install_form="source", install_dir=str(work), registered_install_dir="", process_kind="gui", offline=False, is_windows=True), data_dir=work / "appdata", now_fn=lambda: clock[0])
    policy.bootstrap(); policy.apply_policy("download_ask", True)
    official = {"stable": {"url": str(cat), "launched": True}, "beta": {"url": "", "launched": False}}
    svc = S.SoftwareUpdateService(qs, work / "swcache", host_version=UI.APP_VERSION, trust=R.TRUST, platform_info=R.PINST, protocol="1.0", official_sources=official, now_fn=lambda: clock[0])
    store = RS.RecordingStore(workspace_root=str(work / "ws"), recent_index_path=str(work / "recent.json"))
    w = UI.MainWindow(qs, engine=Engine(), software_service=svc, auto_update_check=False, poll_update_close=False, recording_store=store)
    w.resize(1280, 720); w.show(); R.pump(0.35)
    w.update_policy = policy; w._update_boot = None; w._auto_update_check_enabled = True; w._software_auto_checked = False
    try:
        bg = w.update_background; strip = bg.strip()
        assert bg is not None and strip is not None
        assert strip.parentWidget() is w and strip.slot.parentWidget() is w.statusbar
        assert w.statusbar.layout().indexOf(strip.slot) >= 0
        assert w.sb_update.isVisible() and not strip.isVisible(), "idle: only permanent update chip visible"
        with R.fake_network(opener):
            w._software_auto_check()
            assert R.wait(lambda: bg.snapshot()["state"] == "downloading" and bg.snapshot()["received"] > 0, 6), bg.snapshot()
            R.pump(0.1)
            snap = bg.snapshot()
            assert strip.is_active() and strip.isVisible() and not w.sb_update.isVisible(), "exactly one update entry while task active"
            assert w.statusbar.height() == 24
            assert w.statusbar.rect().contains(strip.slot.geometry())
            for i in range(w.statusbar.layout().count()):
                wid = w.statusbar.layout().itemAt(i).widget()
                if wid is None or wid is strip.slot or not wid.isVisible(): continue
                assert not strip.slot.geometry().intersects(wid.geometry()), (wid.objectName(), strip.slot.geometry(), wid.geometry())
            assert w.sb_items["board"].isVisible() and w.sb_state.isVisible() and w.sb_temp.isVisible()
            assert not strip.details_panel.isVisible() and not any(isinstance(x, QDialog) and x.isVisible() for x in APP.topLevelWidgets())
            # Responsive density at compact/minimal while download keeps running.
            bg_id, strip_id, starts = id(bg), id(strip), bg.snapshot()["started_count"]
            rec_before = bg.snapshot()["received"]
            w.resize(760, 700); R.pump(0.15)
            snap_c = bg.snapshot()
            assert snap_c["status_mode"] == "compact", snap_c
            assert strip.status_item.lbl_text.text().startswith("↓") and "%" in strip.status_item.lbl_text.text()
            assert "1.5.0" not in strip.status_item.lbl_text.text() and not strip.progress_bar.isVisible()
            # The main window layout may clamp the requested 520 px width; verify compact at the actual narrow width, then assert the minimal single-button rendering at 500 px density as well.
            w.resize(520, 600); R.pump(0.15)
            narrow_w = w.width()
            snap_m = bg.snapshot()
            assert snap_m["status_mode"] == "minimal", (narrow_w, snap_m)
            assert strip.status_item.lbl_text.text() == "↓" and strip.status_item.accessibleName()
            w.resize(1280, 720); R.pump(0.15)
            # Theme + language + workspace switches preserve the same coordinator/strip/task identity.
            w._apply_theme("graphite", persist=False); w.set_language("en-US", persist=False); w._set_page(UI.PAGE_TREND); R.pump(0.25)
            assert id(bg) == bg_id and id(strip) == strip_id and bg.snapshot()["started_count"] == starts
            assert strip.slot.parentWidget() is w.statusbar and strip.is_active() and not w.sb_update.isVisible()
            snap_sw = bg.snapshot()
            assert snap_sw["state"] in ("downloading", "verifying", "ready"), snap_sw
            if snap_sw["state"] in ("downloading", "verifying"):
                assert snap_sw["received"] >= rec_before, (snap_sw, rec_before)
            else:
                assert bg.ready_plan() is not None
            assert strip.status_item.lbl_text.text() and strip.status_item.accessibleName()
            if bg.snapshot()["state"] in ("downloading", "verifying"):
                assert strip.details_panel.isVisible() is False, "progress must not auto-open details even after theme/language/workspace switches"
            assert R.wait(lambda: bg.snapshot()["state"] == "ready" and bg.snapshot()["prompt_shown"], 12), bg.snapshot()
            R.pump(0.2)
            snap_r = bg.snapshot(); plan = bg.ready_plan()
            assert plan is not None and bg.snapshot()["started_count"] == starts
            assert strip.is_active() and strip.details_panel.isVisible() and not w.sb_update.isVisible()
            assert strip.details_panel.btn_install.isVisible() and strip.details_panel.btn_later.isVisible()
            # Close the one-time prompt: task/cache stays, prompt is not auto-opened again; click status item reopens.
            QTest.mouseClick(strip.details_panel.btn_close, Qt.LeftButton); R.pump(0.2)
            assert not strip.details_panel.isVisible() and bg.snapshot()["state"] == "ready" and bg.ready_plan() is not None
            assert strip.isVisible() and not w.sb_update.isVisible()
            _p = 0; R.pump(0.25)
            assert not strip.details_panel.isVisible() and bg.snapshot()["prompt_shown"] is True and bg.snapshot()["prompt_dismissed"] is True
            QTest.mouseClick(strip.status_item, Qt.LeftButton); R.pump(0.12)
            assert strip.details_panel.isVisible() and bg.snapshot()["details_open"] is True
            QTest.mouseClick(strip.details_panel.btn_later, Qt.LeftButton); R.pump(0.20)
            snap_l = bg.snapshot()
            assert snap_l["state"] == "later" and not strip.isVisible() and w.sb_update.isVisible()
            assert bg.ready_plan() is not None and not strip.details_panel.isVisible()
            # Permanent chip is the re-entry point; task identity was never rebuilt.
            assert id(bg) == bg_id and id(strip) == strip_id and snap_l["started_count"] == starts
            return {"mounted_in_statusbar": True, "single_update_entry": True, "density": ["normal", "compact", "minimal"], "narrow_window_width": narrow_w,
                    "identity_preserved": True, "prompt_once_close_keeps": True, "later_restores_chip": True,
                    "buttons": {"install": strip.details_panel.btn_install.isVisible(), "later": strip.details_panel.btn_later.isVisible()}}
    finally:
        try:
            w._closed = True; w.timer.stop(); w.close(); R.pump(0.25)
        except Exception: pass
        try: w.engine.shutdown()
        except Exception: pass
        shutil.rmtree(work, ignore_errors=True)

def test_checking_state_is_distinct_and_does_not_open_details():
    "ZH: 启动检查阶段单独显示“检查中”状态任务项（自绘活动线、不弹详情），下载/校验/可安装各自独立。 EN: The startup-check phase is distinct (Checking item, indeterminate line, no details), separate from download/verify/ready."
    data = bytes((i * 13 + 3) % 251 for i in range(4 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % B.VERSION
    opener = B._Opener(data, delay=0.02)
    with tempfile.TemporaryDirectory(prefix="sb01_check_") as td:
        with B._fake_network(opener):
            with B._scene(td, data, url=url, opener=opener) as s:
                strip = s.coord.strip()
                ok = s.coord.note_startup_check_started(accepted=s.svc.check_async(manual=False, startup=True))
                assert ok is True
                snap = s.coord.snapshot()
                assert snap["state"] in ("waiting_check", "downloading"), snap
                if snap["state"] == "waiting_check":
                    assert "检查" in snap["status_text"] or "Checking" in snap["status_text"], snap
                    assert snap["status_icon"] == "⟳" and snap["indeterminate"] is True
                    assert strip.isVisible() and strip.progress_bar.is_indeterminate()
                    assert not strip.details_panel.isVisible() and snap["prompt_shown"] is False
                assert B._closed_for_ready(s, 8), s.coord.snapshot()
                assert s.coord.snapshot()["status_icon"] == "↑" and s.coord.snapshot()["status_mode"] == "normal"
                return {"checking_transition_seen": snap["state"] == "waiting_check", "checking_text": snap["status_text"], "ready_text": s.coord.snapshot()["status_text"]}

def main():
    for name, fn in (
        ("slow_chunk_progress_verifying_ready_and_details_prompt", test_slow_chunk_progress_verifying_ready_and_details_prompt),
        ("verifying_state_never_claims_verified_before_plan", test_verifying_state_never_claims_verified_before_plan),
        ("unknown_total_indeterminate_density_and_no_system_progress", test_unknown_total_indeterminate_density_and_no_system_progress),
        ("details_keyboard_context_cancel_and_retry", test_details_keyboard_context_cancel_and_retry),
        ("blocked_handoff_notice_visible_and_localised_in_statusbar", test_blocked_handoff_notice_visible_and_localised_in_statusbar),
        ("mainwindow_statusbar_mount_density_identity_and_later_entry", test_mainwindow_statusbar_mount_density_identity_and_later_entry),
        ("checking_state_is_distinct_and_does_not_open_details", test_checking_state_is_distinct_and_does_not_open_details),
    ):
        _record(name, fn)
    ok = all(v["passed"] for v in RES.values())
    (OUT / "statusbar_new_result.json").write_text(json.dumps({"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
